"""Pydantic-схемы Telegram-модуля (WBS 4.5.3)."""

from datetime import datetime

from pydantic import BaseModel, Field


class TelegramLinkResponse(BaseModel):
    """Ответ на генерацию deep-link токена привязки."""

    link_url: str
    token: str
    expires_at: datetime


class TelegramInternalBindRequest(BaseModel):
    """Запрос бота на привязку chat_id к пользователю."""

    token: str = Field(..., min_length=8, max_length=64)
    chat_id: int
    telegram_username: str | None = Field(default=None, max_length=100)