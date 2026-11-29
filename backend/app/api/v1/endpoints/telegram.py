"""Эндпоинты привязки Telegram (WBS 4.5.3)."""

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser
from app.core.config import settings
from app.core.database import get_db
from app.core.errors import ApiError
from app.models.notification import TelegramAuthToken
from app.models.user import User
from app.schemas.auth import UserResponse
from app.schemas.telegram import TelegramInternalBindRequest, TelegramLinkResponse

router = APIRouter()


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def verify_service_token(x_service_token: str | None = Header(default=None)) -> None:
    """Проверяет сервисный токен бота (заголовок X-Service-Token)."""
    expected = settings.TELEGRAM_SERVICE_TOKEN
    if not expected or not x_service_token or not secrets.compare_digest(x_service_token, expected):
        raise ApiError(403, "FORBIDDEN", "Неверный сервисный токен")


@router.post(
    "/link-token",
    response_model=TelegramLinkResponse,
    summary="Генерация одноразового deep-link токена привязки Telegram",
)
def create_link_token(
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> TelegramLinkResponse:
    """Создаёт токен на 10 минут и deep-link вида https://t.me/<bot>?start=<token>."""
    now = datetime.now(timezone.utc)

    # Предыдущие неиспользованные токены пользователя инвалидируем
    db.query(TelegramAuthToken).filter(
        TelegramAuthToken.user_id == current_user.id,
        TelegramAuthToken.is_used.is_(False),
    ).update({"is_used": True})

    token = secrets.token_hex(16)
    expires_at = now + timedelta(minutes=settings.TELEGRAM_LINK_TOKEN_TTL_MINUTES)

    db.add(
        TelegramAuthToken(
            user_id=current_user.id,
            token=token,
            expires_at=expires_at,
            is_used=False,
        )
    )
    db.commit()

    link_url = "https://t.me/%s?start=%s" % (settings.TELEGRAM_BOT_USERNAME, token)
    return TelegramLinkResponse(link_url=link_url, token=token, expires_at=expires_at)


@router.post(
    "/internal/bind",
    response_model=UserResponse,
    summary="Внутренний эндпоинт бота: привязка chat_id",
)
def internal_bind(
    payload: TelegramInternalBindRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_service_token),
) -> User:
    """Погашает одноразовый токен и сохраняет chat_id пользователю."""
    now = datetime.now(timezone.utc)
    # with_for_update защищает от двух одновременных bind по одному токену:
    # второй запрос дождётся коммита первого и увидит is_used=True.
    record = (
        db.query(TelegramAuthToken)
        .filter(TelegramAuthToken.token == payload.token)
        .with_for_update()
        .first()
    )
    expires_at = _as_aware(record.expires_at) if record is not None else None

    if record is None or record.is_used or expires_at is None or expires_at <= now:
        raise ApiError(
            400,
            "INVALID_TOKEN",
            "Ссылка привязки недействительна или устарела",
        )

    user = db.get(User, record.user_id)
    if user is None:
        raise ApiError(400, "INVALID_TOKEN", "Пользователь для токена не найден")

    # chat_id уникален: если он уже привязан к другому аккаунту — отвязываем
    conflict = (
        db.query(User)
        .filter(User.telegram_id == payload.chat_id, User.id != user.id)
        .first()
    )
    if conflict is not None:
        conflict.telegram_id = None
        conflict.telegram_username = None
        # Освобождаем chat_id ДО присвоения новому пользователю: иначе
        # UPDATE-ы уйдут одним батчем и нарушат unique(users.telegram_id).
        db.flush()

    user.telegram_id = payload.chat_id
    user.telegram_username = payload.telegram_username
    record.is_used = True
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            409,
            "TELEGRAM_ALREADY_BOUND",
            "Этот Telegram уже привязан к другому аккаунту",
        )
    db.refresh(user)
    return user


@router.delete(
    "/unlink",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Отвязка Telegram-аккаунта",
)
def unlink_telegram(
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> None:
    """Очищает telegram_id/telegram_username и гасит неиспользованные токены."""
    # После отвязки старые deep-link токены не должны позволить привязать
    # Telegram обратно в течение TTL.
    db.query(TelegramAuthToken).filter(
        TelegramAuthToken.user_id == current_user.id,
        TelegramAuthToken.is_used.is_(False),
    ).update({"is_used": True})
    current_user.telegram_id = None
    current_user.telegram_username = None
    db.commit()
    return None