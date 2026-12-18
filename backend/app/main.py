import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.database import Base, engine
from app.core.errors import ApiError, api_error_handler
from app.core.schema_patches import ensure_lab_works_creator_column, ensure_telegram_user_columns
from app.core.seed import seed_roles_on_startup
from app.core.storage import get_storage
from app.api.v1.api import api_router
from app.services import notifications as notifications_service
from app.models import (  # noqa: F401  (нужны для Base.metadata)
    Comment,
    LabWork,
    NotificationLog,
    Report,
    Role,
    StudentSubmission,
    SubmissionStatusHistory,
    TelegramAuthToken,
    User,
)

logger = logging.getLogger(__name__)


def _ensure_storage_bucket() -> None:
    """Создаёт приватный бакет MinIO при старте (WBS 4.4.2).

    Приложение не падает, если хранилище ещё недоступно: модуль отчётов
    вернёт 500 STORAGE_ERROR при попытке загрузки.
    """
    try:
        get_storage().ensure_bucket()
    except Exception:  # noqa: BLE001 - старт не должен зависеть от MinIO
        logger.exception("MinIO недоступен: бакет не проверен")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB tables on application startup
    Base.metadata.create_all(bind=engine)
    ensure_telegram_user_columns()
    ensure_lab_works_creator_column()
    notifications_service.install()  # WBS 4.5.3: доставка уведомлений
    seed_roles_on_startup()
    _ensure_storage_bucket()
    try:
        yield
    finally:
        notifications_service.shutdown()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="LabFlow — REST API для управления лабораторными работами и дедлайнами группы ВПР42",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API routers
app.include_router(api_router, prefix=settings.API_V1_STR)

# Единый формат ошибок модуля отчётов (code/message/details)
app.add_exception_handler(ApiError, api_error_handler)


_STATUS_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "TOO_MANY_REQUESTS",
    500: "INTERNAL_ERROR",
}


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc: StarletteHTTPException) -> JSONResponse:
    """Единый формат ошибок: detail (совместимость) + code/message."""
    detail = exc.detail if isinstance(exc.detail, str) else "Ошибка запроса"
    payload = {
        "detail": exc.detail,
        "code": _STATUS_ERROR_CODES.get(exc.status_code, "ERROR"),
        "message": detail,
    }
    return JSONResponse(
        status_code=exc.status_code,
        content=payload,
        headers=getattr(exc, "headers", None),
    )


@app.get("/", tags=["Health"])
def root():
    return {
        "status": "online",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs"
    }


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy"}