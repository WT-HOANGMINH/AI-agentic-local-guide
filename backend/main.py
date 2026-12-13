import mimetypes
import os
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import Scope

from backend.database import engine, Base
from backend.models.user import User
from backend.models.place import Place, PlacePrice
from backend.models.preference import UserPreference
from backend.models.itinerary import Itinerary, ItineraryItem
from backend.models.favorite import Favorite
from backend.services.itinerary_migration import ensure_itinerary_data_column
from backend.services import place_repo

from backend.routes.auth import router as auth_router
from backend.routes.users import router as users_router
from backend.routes.places import router as places_router
from backend.routes.favorites import router as favorites_router
from backend.routes.preferences import router as preferences_router
from backend.routes.recommendations import router as recommendations_router
from backend.routes.itineraries import router as itineraries_router
from backend.routes.intents import router as intents_router
from backend.routes.ai_guide import router as ai_guide_router
from backend.routes.agent import router as agent_router


mimetypes.add_type("text/javascript", ".js")


# ==============================================================
# Khoi tao ung dung FastAPI
# ==============================================================

app = FastAPI(
    title="Agentic AI Local Guide",
    description=(
        "He thong Huong dan Du lich Thong minh Da Nang "
        "tich hop Agentic AI, lap lich trinh va quan ly diem den."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)


def _is_production():
    return os.getenv("APP_ENV", "development").lower() == "production"


def _configured_origins(*, https_only=False):
    allowed_schemes = {"https"} if https_only else {"http", "https"}
    origins = set()
    for variable in ("FRONTEND_URL", "PUBLIC_ORIGIN", "APP_URL", "API_BASE_URL"):
        configured_url = os.getenv(variable, "").strip()
        if not configured_url:
            continue

        try:
            parsed = urlsplit(configured_url)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            continue

        if (
            parsed.scheme not in allowed_schemes
            or not hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            continue

        if ":" in hostname:
            hostname = f"[{hostname}]"

        scheme = parsed.scheme
        default_port = 443 if scheme == "https" else 80
        origin = (
            f"{scheme}://{hostname}"
            + (f":{port}" if port and port != default_port else "")
        )
        origins.add(origin)
    return origins


# ============================================
# CSRF PROTECTION - DANANG GUIDE
# ============================================

@app.middleware("http")
async def csrf_origin_guard(request: Request, call_next):

    unsafe_methods = {"POST", "PUT", "PATCH", "DELETE"}

    session_cookie = request.cookies.get("danang_session")

    if request.method in unsafe_methods and session_cookie:

        if _is_production():
            allowed_origins = _configured_origins(https_only=True)
        else:
            allowed_origins = {
                "http://127.0.0.1:5500",
                "http://localhost:5500",
                "http://127.0.0.1:5173",
                "http://localhost:5173",
                "http://127.0.0.1:3000",
                "http://localhost:3000",
                "http://127.0.0.1:8000",
                "http://localhost:8000"
            }

        request_origin = request.headers.get("origin")

        if not request_origin:
            referer = request.headers.get("referer")

            if referer:
                parsed = urlsplit(referer)
                request_origin = f"{parsed.scheme}://{parsed.netloc}"

        if request_origin not in allowed_origins:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "CSRF: request origin not allowed"
                }
            )

    return await call_next(request)

# ==============================================================
# API Validation & Global Error Handling
# ==============================================================

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    details = []

    for error in exc.errors():
        loc = " -> ".join(
            str(item)
            for item in error.get("loc", [])
            if item != "body"
        )

        details.append(
            {
                "field": loc or "request_body",
                "message": error.get(
                    "msg",
                    "Du lieu khong hop le",
                ),
                "type": error.get("type"),
            }
        )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "success": False,
            "error": "Validation Error",
            "status_code": 422,
            "details": details,
        },
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request,
    exc: HTTPException,
):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "error": exc.detail,
            "status_code": exc.status_code,
        },
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def global_unhandled_exception_handler(
    request: Request,
    exc: Exception,
):
    safe_msg = (
        str(exc)
        .encode("ascii", "replace")
        .decode("ascii")
    )

    print(
        f"[Internal Server Error] "
        f"{request.method} {request.url.path}: "
        f"{safe_msg[:150]}"
    )

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "error": (
                "Da xay ra su co noi bo tren may chu. "
                "Vui long thu lai sau."
            ),
            "status_code": 500,
        },
    )


# ==============================================================
# CORS Configuration
# ==============================================================

def _cors_origin_options():
    production = _is_production()
    return {
        "allow_origins": sorted(_configured_origins(https_only=production)),
        "allow_origin_regex": (
            None if production else r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$"
        ),
    }


app.add_middleware(
    CORSMiddleware,
    **_cors_origin_options(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================
# Register API Routes
# ==============================================================

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(places_router)
app.include_router(favorites_router)
app.include_router(preferences_router)
app.include_router(recommendations_router)
app.include_router(itineraries_router)

# API phan loai y dinh bang mo hinh AI da huan luyen
app.include_router(intents_router)

# API AI Local Guide: phan loai cau hoi va tim dia diem
app.include_router(ai_guide_router)

# API Chat cho frontend: POST /agent/chat (dung model intent da train)
app.include_router(agent_router)


# ==============================================================
# Mount Frontend
# ==============================================================

class FrontendStaticFiles(StaticFiles):
    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        if os.path.splitext(full_path)[1].lower() in (".html", ".css", ".js"):
            response.headers["Cache-Control"] = "no-cache"
        return response


frontend_dir = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "frontend",
)

if os.path.isdir(frontend_dir):
    app.mount(
        "/app",
        FrontendStaticFiles(directory=frontend_dir, html=True),
        name="frontend_app",
    )


# ==============================================================
# Initialize Database and Seed Demo Data
# ==============================================================

def _verify_production_database():
    target = "connection"
    try:
        with engine.connect() as connection:
            for table in Base.metadata.sorted_tables:
                target = table.name
                connection.execute(select(table).limit(0))
    except SQLAlchemyError:
        raise RuntimeError(f"Production database readiness check failed ({target}).") from None


@app.on_event("startup")
def startup_event():
    production = _is_production()
    try:
        import threading
        from backend.services.llm_service import warmup_ollama

        if production:
            _verify_production_database()
            print("Production database schema is readable.")

        threading.Thread(target=warmup_ollama, daemon=True).start()
        if production:
            return

        Base.metadata.create_all(bind=engine)
        ensure_itinerary_data_column(engine)
        print("Database tables initialized successfully.")

        from backend.seed_places import (
            ensure_rating_column,
            ensure_place_detail_columns,
            normalize_place_categories,
        )

        ensure_rating_column()
        ensure_place_detail_columns()
        normalize_place_categories()

        from backend.database import SessionLocal
        from backend.services.auth_service import get_password_hash

        db = SessionLocal()

        try:
            # Tao tai khoan admin mau neu chua co tai khoan
            if (
                os.getenv("APP_ENV", "development").lower() == "development"
                and os.getenv("ENABLE_DEMO_ADMIN", "false").lower() == "true"
                and db.query(User).count() == 0
            ):
                demo_user = User(
                    username="admin",
                    email="admin@localguide.vn",
                    password=get_password_hash("admin123"),
                    role="admin",
                    is_active=True,
                )

                db.add(demo_user)
                db.commit()

                print(
                    "[Seeder] Demo admin account created: "
                    "admin@localguide.vn"
                )

            # Nap dia diem mau neu bang Place dang rong
            # (de nap day du hon, chay: python -X utf8 -m backend.seed_places)
            if db.query(Place).count() == 0:
                from backend.seed_places import main as seed_places_main
                seed_places_main()
                print("[Seeder] Khoi tao danh sach dia diem day du cho Da Nang.")

        finally:
            db.close()

    except Exception as error:
        if production:
            raise

        # Local: hien thi canh bao de debug
        safe_msg = (
            str(error)
            .encode("ascii", "replace")
            .decode("ascii")
        )
        print(f"Database connection warning: {safe_msg}")

# ==============================================================
# Home API
# ==============================================================


@app.get("/")
def root():
    return RedirectResponse(
        url="/app/index.html",
        status_code=302
    )

# ==============================================================
# Backend Health Check
# ==============================================================

@app.get("/health")
def health():
    return {
        "status": "OK"
    }

# ==============================================================
# Database Connection Test
# ==============================================================

@app.get("/db-test")
def database_test():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            active_places_count = connection.execute(
                text(
                    "SELECT COUNT(*) FROM places "
                    "WHERE is_active = :is_active"
                ),
                {"is_active": True},
            ).scalar_one()

        return {
            "status": "OK",
            "database": engine.dialect.name,
            "active_places_count": active_places_count,
        }

    except Exception as error:
        print(
            "[Database] Readiness check failed:",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Unable to query the application database.",
        ) from error


@app.get("/api/health/database")
def database_health():
    """Report live database counts without exposing connection details."""
    active_danang = (
        Place.is_active.is_(True),
        place_repo.in_danang_filter(Place),
    )
    try:
        with engine.connect() as connection:
            total_places = connection.execute(
                select(func.count(Place.id))
            ).scalar_one()
            active_places = connection.execute(
                select(func.count(Place.id)).where(Place.is_active.is_(True))
            ).scalar_one()
            danang_active = connection.execute(
                select(func.count(Place.id)).where(*active_danang)
            ).scalar_one()
            restaurants = connection.execute(
                select(func.count(Place.id)).where(
                    *active_danang,
                    Place.category == "restaurant",
                )
            ).scalar_one()
            attractions = connection.execute(
                select(func.count(Place.id)).where(
                    *active_danang,
                    Place.category == "tourist_attraction",
                )
            ).scalar_one()
            valid_coordinates = connection.execute(
                select(func.count(Place.id)).where(
                    *active_danang,
                    Place.latitude.between(-90, 90),
                    Place.longitude.between(-180, 180),
                )
            ).scalar_one()
            with_prices = connection.execute(
                select(func.count(func.distinct(Place.id)))
                .select_from(Place)
                .join(PlacePrice, PlacePrice.place_id == Place.id)
                .where(*active_danang)
            ).scalar_one()

        return {
            "status": "OK",
            "database": engine.dialect.name,
            "scope": "Da Nang",
            "counts": {
                "total_places": total_places,
                "active_places": active_places,
                "active_danang_pois": danang_active,
                "restaurants": restaurants,
                "attractions": attractions,
                "valid_coordinates": valid_coordinates,
                "pois_with_price_records": with_prices,
            },
        }
    except Exception as error:
        print(
            "[Database] Diagnostics failed:",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Database diagnostics are unavailable.",
        ) from error
