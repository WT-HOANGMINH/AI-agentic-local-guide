
import os
import logging
import re
import urllib.parse
from typing import Literal

import httpx

from dotenv import load_dotenv
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from google.auth.exceptions import GoogleAuthError

from backend.auth_utils import get_current_user
from backend.database import get_db
from backend.models.user import User
from backend.schemas.auth import LoginRequest, LoginResponse
from backend.schemas.user import UserRegister, UserResponse
from backend.services import oauth_service
from backend.services.auth_service import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    create_access_token,
    get_password_hash,
    verify_password,
)

logger = logging.getLogger(__name__)

# ==============================================
# CONFIGURATION
# ==============================================

load_dotenv()

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()

SESSION_COOKIE = "danang_session"
STATE_COOKIE = "google_oauth_state"
FACEBOOK_STATE_COOKIE = "facebook_oauth_state"

IS_PRODUCTION = (
    os.getenv("APP_ENV", "development").strip().lower()
    == "production"
)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


# ==============================================
# REGISTER
# ==============================================

@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Đăng ký tài khoản mới"
)
def register(
    user_data: UserRegister,
    db: Session = Depends(get_db)
):
    existing_username = db.query(User).filter(
        User.username == user_data.username.strip()
    ).first()

    if existing_username:
        raise HTTPException(
            status_code=400,
            detail="Tên người dùng đã được sử dụng"
        )

    existing_email = db.query(User).filter(
        User.email == user_data.email.strip().lower()
    ).first()

    if existing_email:
        raise HTTPException(
            status_code=400,
            detail="Email đã được đăng ký"
        )

    new_user = User(
        username=user_data.username.strip(),
        email=user_data.email.strip().lower(),
        password=get_password_hash(
            user_data.password
        ),
        role="user",
        is_active=True,
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return new_user


# ==============================================
# EMAIL LOGIN
# ==============================================

@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Đăng nhập bằng email"
)
def login(
    login_data: LoginRequest,
    response: Response,
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(
        User.email == login_data.email.strip().lower()
    ).first()

    if not user or not verify_password(
        login_data.password,
        user.password
    ):
        raise HTTPException(
            status_code=401,
            detail="Email hoặc mật khẩu không chính xác"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="Tài khoản đã bị vô hiệu hóa"
        )

    access_token = create_access_token({
        "sub": str(user.id),
        "username": user.username,
        "role": user.role
    })
    _clear_session_cookies(response)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role
    }


# ==============================================
# CURRENT USER
# ==============================================

@router.get(
    "/me",
    response_model=UserResponse,
    summary="Lấy thông tin người dùng"
)
def read_current_user(
    current_user: User = Depends(get_current_user)
):
    return current_user


# ==============================================
# SOCIAL LOGIN (AUTHORIZATION CODE FLOW)
# ==============================================

@router.post("/google", status_code=status.HTTP_410_GONE)
def google_legacy_login():
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Đăng nhập Google phải thực hiện qua OAuth 2.0.",
    )


@router.post("/facebook", status_code=status.HTTP_410_GONE)
def facebook_legacy_login():
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Đăng nhập Facebook phải thực hiện qua OAuth 2.0.",
    )


Provider = Literal["google", "facebook"]


def _oauth_configuration(provider: Provider) -> tuple[str, str, str]:
    provider_env = provider.upper()
    callback_path = f"/auth/{provider}/callback"
    redirect_uri = os.getenv(f"{provider_env}_REDIRECT_URI", "").strip()
    if not redirect_uri and not IS_PRODUCTION:
        redirect_uri = "http://127.0.0.1:8000" + callback_path
    if provider == "google":
        id_key, secret_key = "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"
        client_id, client_secret = GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    else:
        id_key, secret_key = "FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET"
        client_id, client_secret = os.getenv(id_key, "").strip(), os.getenv(secret_key, "").strip()

    try:
        parsed = urllib.parse.urlsplit(redirect_uri)
        valid_redirect = (
            parsed.scheme in ({"https"} if IS_PRODUCTION else {"http", "https"})
            and parsed.hostname and parsed.path == callback_path
            and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
        )
        _oauth_redirect_url(provider, success=True)
    except ValueError:
        valid_redirect = False

    if not client_id or not client_secret or not valid_redirect:
        raise HTTPException(
            status_code=503,
            detail=f"OAuth chưa được cấu hình. Kiểm tra {id_key}, {secret_key}, "
                   f"{provider_env}_REDIRECT_URI và FRONTEND_URL/PUBLIC_ORIGIN.",
        )
    return client_id, client_secret, redirect_uri


def _facebook_version() -> str:
    version = os.getenv("FACEBOOK_GRAPH_VERSION", "v24.0").strip()
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise HTTPException(status_code=503, detail="FACEBOOK_GRAPH_VERSION không hợp lệ.")
    return version


def _session_cookie_samesite() -> str:
    return "none" if IS_PRODUCTION else "lax"


def _oauth_redirect_url(provider: str, success: bool, result: str | None = None) -> str:
    frontend_url = (os.getenv("FRONTEND_URL") or os.getenv("PUBLIC_ORIGIN", "")).strip().rstrip("/")
    if frontend_url:
        parsed = urllib.parse.urlsplit(frontend_url)
        if (
            parsed.scheme not in ({"https"} if IS_PRODUCTION else {"http", "https"})
            or not parsed.hostname or parsed.path not in {"", "/app"}
            or parsed.username or parsed.password or parsed.query or parsed.fragment
        ):
            raise ValueError("Invalid OAuth frontend URL")
        frontend_url = f"{parsed.scheme}://{parsed.netloc}"

    page = "index.html" if success else "login.html"
    params = {"auth": "success" if success else "error", "provider": provider}
    if result:
        params["result"] = result
    return f"{frontend_url}/app/{page}?{urllib.parse.urlencode(params)}"


def _oauth_session_response(user: User, provider: str) -> RedirectResponse:
    token = create_access_token({
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
    })
    response = _oauth_redirect(provider, success=True)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite=_session_cookie_samesite(),
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    return response


def _state_cookie(provider: Provider) -> str:
    return STATE_COOKIE if provider == "google" else FACEBOOK_STATE_COOKIE


def _delete_oauth_state(response: Response, provider: Provider):
    response.delete_cookie(
        key=_state_cookie(provider),
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
        path="/",
    )


def _oauth_redirect(provider: Provider, success: bool, result: str | None = None) -> RedirectResponse:
    response = RedirectResponse(_oauth_redirect_url(provider, success, result), status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    _delete_oauth_state(response, provider)
    return response


def _start_oauth(response: Response, provider: Provider, link_user_id: int | None = None):
    client_id, _, redirect_uri = _oauth_configuration(provider)
    if provider == "google":
        url = "https://accounts.google.com/o/oauth2/v2/auth"
        provider_params = {"scope": "openid email profile", "prompt": "select_account"}
    else:
        url = f"https://www.facebook.com/{_facebook_version()}/dialog/oauth"
        provider_params = {"scope": "email,public_profile"}

    flow, state_cookie = oauth_service.issue_oauth_flow(provider, link_user_id)
    response.set_cookie(
        key=_state_cookie(provider),
        value=state_cookie,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
        max_age=oauth_service.STATE_TTL_SECONDS,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": flow["state"],
        **provider_params,
    }
    if provider == "google":
        params["nonce"] = flow["nonce"]
    result = {"auth_url": url + "?" + urllib.parse.urlencode(params)}
    if provider == "facebook":
        result["client_id"] = client_id
    return result


@router.get("/google/url")
def get_google_auth_url(response: Response):
    return _start_oauth(response, "google")


@router.get("/facebook/url")
def get_facebook_auth_url(response: Response):
    return _start_oauth(response, "facebook")


@router.post("/{provider}/link")
def start_oauth_link(
    provider: Provider,
    response: Response,
    current_user: User = Depends(get_current_user),
):
    return _start_oauth(response, provider, link_user_id=current_user.id)


def _finish_oauth(
    provider: Provider, request: Request, code: str | None, state: str | None, error: str | None, db: Session,
):
    flow = oauth_service.read_oauth_flow(request.cookies.get(_state_cookie(provider)), provider, state)
    if flow is None:
        raise HTTPException(status_code=400, detail="OAuth state không hợp lệ")

    client_id, client_secret, redirect_uri = _oauth_configuration(provider)
    if error or not code:
        return _oauth_redirect(provider, success=False)

    try:
        if provider == "google":
            profile = oauth_service.google_profile(client_id, client_secret, redirect_uri, code, flow["nonce"])
        else:
            profile = oauth_service.facebook_profile(client_id, client_secret, redirect_uri, code, _facebook_version())
    except (httpx.HTTPError, GoogleAuthError, ValueError) as exc:
        logger.warning("%s OAuth provider verification failed: %s", provider, type(exc).__name__)
        return _oauth_redirect(provider, success=False)

    link_user_id = flow["link_user_id"]
    try:
        user = oauth_service.resolve_oauth_user(db, provider, profile, link_user_id)
        if user is None or not user.is_active:
            return _oauth_redirect(provider, success=False)
    except oauth_service.OAuthAccountConflict:
        reason = "link_required" if link_user_id is None else "link_conflict"
        return _oauth_redirect(provider, success=False, result=reason)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("%s OAuth database operation failed: %s", provider, type(exc).__name__)
        return _oauth_redirect(provider, success=False)

    if link_user_id is not None:
        return _oauth_redirect(provider, success=True, result="linked")
    return _oauth_session_response(user, provider)


@router.get("/google/callback")
def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    return _finish_oauth("google", request, code, state, error, db)


@router.get("/facebook/callback")
def facebook_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    return _finish_oauth("facebook", request, code, state, error, db)


def _clear_session_cookies(response: Response):
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=IS_PRODUCTION,
        samesite=_session_cookie_samesite(),
    )
    _delete_oauth_state(response, "google")
    _delete_oauth_state(response, "facebook")


@router.post("/logout")
def logout():
    response = Response(status_code=204)
    _clear_session_cookies(response)
    return response
