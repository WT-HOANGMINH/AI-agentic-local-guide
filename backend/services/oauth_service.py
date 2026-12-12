import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
from email_validator import EmailNotValidError, validate_email
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from jose import JWTError, jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models.user import OAuthIdentity, User
from backend.services.auth_service import ALGORITHM, SECRET_KEY, get_password_hash


STATE_TTL_SECONDS = 600
STATE_AUDIENCE = "danang-oauth-flow"
FACEBOOK_GRAPH_URL = "https://graph.facebook.com/"
PROVIDER_TIMEOUT = 10.0

# Meta requires credentials in server-to-server GET query strings. Suppress
# HTTPX's full-URL log for Graph requests, even if INFO logging is enabled.
logging.getLogger("httpx").addFilter(lambda record: FACEBOOK_GRAPH_URL not in record.getMessage())


@dataclass(frozen=True)
class OAuthProfile:
    subject: str
    email: str | None
    name: str | None


class OAuthAccountConflict(Exception):
    """An existing account requires explicit association or is already linked."""


class OAuthSignupEmailRequired(Exception):
    """New accounts must have an email until email-less signup is enabled."""


def oauth_nonce_matches(expected, received) -> bool:
    return bool(
        isinstance(expected, str) and expected.isascii()
        and isinstance(received, str) and received.isascii()
        and hmac.compare_digest(expected, received)
    )


def issue_oauth_flow(provider: str, user_id: int | None):
    claims = {
        "aud": STATE_AUDIENCE,
        "exp": datetime.now(timezone.utc) + timedelta(seconds=STATE_TTL_SECONDS),
        "provider": provider,
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32) if provider == "google" else None,
        "link_user_id": user_id,
    }
    return claims, jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)


def read_oauth_flow(cookie: str, provider: str, state: str):
    if not cookie or not state:
        return None
    try:
        claims = jwt.decode(
            cookie, SECRET_KEY, algorithms=[ALGORITHM], audience=STATE_AUDIENCE,
            options={"require_aud": True, "require_exp": True},
        )
    except JWTError:
        return None
    if claims.get("provider") != provider or not oauth_nonce_matches(claims.get("state"), state):
        return None
    return claims


def _provider_json(response: httpx.Response) -> dict:
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or "error" in payload:
        raise ValueError("Invalid OAuth provider response")
    return payload


def _normalized_email(value) -> str | None:
    if not isinstance(value, str) or len(value.strip()) > 100:
        return None
    try:
        email = validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        return None
    return email if len(email) <= 100 else None


def google_profile(client_id: str, secret: str, redirect: str, code: str, nonce: str) -> OAuthProfile:
    token = _provider_json(httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client_id,
            "client_secret": secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect,
        },
        timeout=PROVIDER_TIMEOUT,
    )).get("id_token")
    if not isinstance(token, str) or not token:
        raise ValueError("Google ID token is missing")
    claims = id_token.verify_oauth2_token(token, google_requests.Request(), client_id)
    subject = claims.get("sub")
    email = _normalized_email(claims.get("email"))
    if (
        not isinstance(subject, str) or not subject.strip() or len(subject) > 255
        or claims.get("email_verified") is not True or email is None
        or not oauth_nonce_matches(nonce, claims.get("nonce"))
    ):
        raise ValueError("Google identity claims are invalid")
    name = claims.get("name")
    return OAuthProfile(subject, email, name if isinstance(name, str) else None)


def facebook_profile(app_id: str, secret: str, redirect: str, code: str, version: str) -> OAuthProfile:
    graph = FACEBOOK_GRAPH_URL + version
    token = _provider_json(httpx.get(
        f"{graph}/oauth/access_token",
        params={"client_id": app_id, "client_secret": secret, "redirect_uri": redirect, "code": code},
        timeout=PROVIDER_TIMEOUT,
    )).get("access_token")
    if not isinstance(token, str) or not token:
        raise ValueError("Facebook access token is missing")

    checked = _provider_json(httpx.get(
        f"{graph}/debug_token",
        params={"input_token": token, "access_token": f"{app_id}|{secret}"},
        timeout=PROVIDER_TIMEOUT,
    )).get("data")
    now = datetime.now(timezone.utc).timestamp()
    if (
        not isinstance(checked, dict) or checked.get("is_valid") is not True
        or str(checked.get("app_id")) != app_id or checked.get("type") != "USER"
        or any(
            expiry is not None and (type(expiry) is not int or expiry != 0 and expiry <= now)
            for expiry in (checked.get("expires_at"), checked.get("data_access_expires_at"))
        )
    ):
        raise ValueError("Facebook access token is invalid")

    subject = checked.get("user_id")
    if not isinstance(subject, str) or not re.fullmatch(r"[0-9]{1,64}", subject):
        raise ValueError("Facebook user ID is invalid")
    profile = _provider_json(httpx.get(
        f"{graph}/me",
        params={
            "fields": "id,name,email",
            "appsecret_proof": hmac.digest(secret.encode(), token.encode(), "sha256").hex(),
        },
        headers={"Authorization": f"Bearer {token}"},
        timeout=PROVIDER_TIMEOUT,
    ))
    if profile.get("id") != subject:
        raise ValueError("Facebook profile does not match the token")
    name = profile.get("name")
    return OAuthProfile(f"{app_id}:{subject}", _normalized_email(profile.get("email")),
                        name if isinstance(name, str) else None)


def resolve_oauth_user(
    db: Session,
    provider: str,
    profile: OAuthProfile,
    link_user_id: int | None,
    *,
    allow_emailless_signup: bool = True,
) -> User:
    identity_key = (provider, profile.subject)
    identity = db.get(OAuthIdentity, identity_key)
    if identity is not None:
        if link_user_id is not None and identity.user_id != link_user_id:
            raise OAuthAccountConflict
        return identity.user

    if link_user_id is not None:
        user = db.get(User, link_user_id)
        if user is None or not user.is_active:
            raise OAuthAccountConflict
    else:
        if profile.email is None and not allow_emailless_signup:
            raise OAuthSignupEmailRequired
        if profile.email and db.query(User.id).filter(User.email == profile.email).first():
            # Another callback may have committed this identity since the first lookup.
            identity = db.get(OAuthIdentity, identity_key)
            if identity is not None:
                return identity.user
            raise OAuthAccountConflict
        name = profile.name or (profile.email.split("@", 1)[0] if profile.email else "")
        base = "_".join(name.split())[:35] or f"{provider}_user"
        user = User(
            username=f"{base}_{uuid4().hex[:8]}",
            email=profile.email,
            password=get_password_hash(secrets.token_urlsafe(32)),
            is_active=True,
            role="user",
        )

    db.add(OAuthIdentity(provider=provider, subject=profile.subject, user=user))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # A simultaneous callback for this same identity may have won the insert.
        identity = db.get(OAuthIdentity, identity_key)
        if identity is not None:
            if link_user_id is None or identity.user_id == link_user_id:
                return identity.user
            raise OAuthAccountConflict from None
        if link_user_id is not None:
            if db.query(OAuthIdentity).filter_by(user_id=link_user_id, provider=provider).first():
                raise OAuthAccountConflict from None
        elif profile.email and db.query(User.id).filter(User.email == profile.email).first():
            raise OAuthAccountConflict from None
        raise
    return user
