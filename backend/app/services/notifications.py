"""Доставка Telegram-уведомлений: отправка и retry (WBS 4.5.3).

Граница ответственности (см. app/services/notification_events.py):

* 4.6.2 — решает, КОГДА, КОМУ и КАКОЕ событие отправить, формирует текст;
* 4.5.3 (этот модуль) — КАК доставить: журнал, Bot API, повторы, ошибки.

Реализация подключается через notification_events.set_notification_gateway()
при старте приложения (main.lifespan).
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.notification import NotificationLog
from app.models.user import User
from app.services import notification_events

logger = logging.getLogger(__name__)

# Первая попытка + 3 retry (5 с → 15 с → 45 с), как в спецификации TG §4.3.
MAX_ATTEMPTS = 4
BACKOFF_SECONDS = (5, 15, 45)
# Периодический воркер подхватывает записи, у которых наступил next_retry_at,
# даже если новых событий в приложении нет.
DISPATCH_INTERVAL_SECONDS = 5

# Постоянные ошибки Telegram: повторять бессмысленно
_PERMANENT_ERROR_MARKERS = (
    "403",
    "400",
    "chat not found",
    "bot was blocked",
    "bot was kicked",
)

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tg-notify")

# Один диспетчер на процесс: не даём фоновому воркеру и executor'у
# одновременно отправить одну и ту же запись.
_dispatch_lock = threading.Lock()
_worker_lock = threading.Lock()
_worker_stop = threading.Event()
_worker_thread: threading.Thread | None = None


# --------------------------------------------------------------------------- #
# Gateway: события 4.6.2 + немедленная постановка доставки в фон
# --------------------------------------------------------------------------- #

class TelegramNotificationGateway(notification_events.DatabaseNotificationGateway):
    """Складывает события в notification_logs и планирует отправку."""

    def notify_new_submission(self, db: Session, event) -> None:
        super().notify_new_submission(db, event)
        schedule_dispatch()

    def notify_status_changed(self, db: Session, event) -> None:
        super().notify_status_changed(db, event)
        schedule_dispatch()

    def notify_new_comment(self, db: Session, event) -> None:
        super().notify_new_comment(db, event)
        schedule_dispatch()


def install() -> None:
    """Подключает доставку к интеграционному слою 4.6.2 и запускает retry-воркер."""
    notification_events.set_notification_gateway(TelegramNotificationGateway())
    start_worker()


def shutdown() -> None:
    """Останавливает фоновый воркер при завершении приложения."""
    stop_worker()


# --------------------------------------------------------------------------- #
# Отправка и retry
# --------------------------------------------------------------------------- #

def _send_telegram_message(
    chat_id: int,
    text: str,
    parse_mode: str | None = "HTML",
) -> tuple[bool, str | None, int | None]:
    """Отправляет сообщение. Возвращает (успех, текст ошибки, retry_after)."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return False, "TELEGRAM_BOT_TOKEN не задан", None

    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        response = httpx.post(
            "https://api.telegram.org/bot%s/sendMessage" % token,
            json=payload,
            timeout=10.0,
        )
    except httpx.HTTPError as error:
        return False, "network: %s" % error, None

    try:
        body = response.json()
    except ValueError:
        body = {}

    if response.status_code == 200 and body.get("ok"):
        return True, None, None

    retry_after = (body.get("parameters") or {}).get("retry_after")
    description = body.get("description") or response.text[:200]
    return False, "%s: %s" % (response.status_code, description), retry_after


def _is_permanent_error(error: str | None) -> bool:
    if not error:
        return False
    lowered = error.lower()
    return any(marker in lowered for marker in _PERMANENT_ERROR_MARKERS)


def process_notification(db: Session, log: NotificationLog) -> NotificationLog:
    """Выполняет одну попытку отправки и обновляет запись журнала."""
    if log.status in ("sent", "failed", "skipped"):
        return log

    if not settings.TELEGRAM_BOT_TOKEN:
        # Локальный режим без бота: не копим бессмысленные retry
        log.status = "skipped"
        log.last_error = "TELEGRAM_BOT_TOKEN не задан"
        db.commit()
        return log

    if not log.telegram_chat_id:
        log.status = "skipped"
        log.last_error = "Telegram не привязан"
        db.commit()
        return log

    # Пока запись ждала retry, пользователь мог отвязать Telegram или
    # выключить уведомления. Не отправляем на устаревший chat_id.
    recipient = db.get(User, log.recipient_id)
    if (
        recipient is None
        or not recipient.notifications_enabled
        or recipient.telegram_id != log.telegram_chat_id
    ):
        log.status = "skipped"
        log.last_error = "Получатель отключил уведомления или отвязал Telegram"
        db.commit()
        return log

    ok, error, retry_after = _send_telegram_message(log.telegram_chat_id, log.message_text)

    # Fallback: Telegram не смог разобрать HTML -> пробуем plain-text
    if not ok and error and "can't parse entities" in error.lower():
        ok, error, retry_after = _send_telegram_message(
            log.telegram_chat_id, log.message_text, parse_mode=None
        )

    log.attempts += 1
    now = datetime.now(timezone.utc)

    if ok:
        log.status = "sent"
        log.sent_at = now
        log.last_error = None
        log.next_retry_at = None
    else:
        log.last_error = error
        if _is_permanent_error(error) or log.attempts >= MAX_ATTEMPTS:
            log.status = "failed"
            log.next_retry_at = None
        else:
            log.status = "retrying"
            delay = int(retry_after) + 1 if retry_after else BACKOFF_SECONDS[
                min(log.attempts - 1, len(BACKOFF_SECONDS) - 1)
            ]
            log.next_retry_at = now + timedelta(seconds=delay)

    db.commit()
    return log


def send_due_notifications(limit: int = 50) -> int:
    """Отправляет все pending/retrying записи, у которых наступило время."""
    db = SessionLocal()
    processed = 0
    try:
        now = datetime.now(timezone.utc)
        logs = (
            db.query(NotificationLog)
            .filter(NotificationLog.status.in_(("pending", "retrying")))
            .filter(
                or_(
                    NotificationLog.next_retry_at.is_(None),
                    NotificationLog.next_retry_at <= now,
                )
            )
            .order_by(NotificationLog.id.asc())
            .limit(limit)
            .all()
        )
        for log in logs:
            process_notification(db, log)
            processed += 1
        return processed
    finally:
        db.close()


def _safe_send_due() -> None:
    # Воркер и executor не должны одновременно разбирать одну очередь.
    if not _dispatch_lock.acquire(blocking=False):
        return
    try:
        send_due_notifications()
    except Exception:  # noqa: BLE001 - фоновая задача не должна падать
        logger.exception("Сбой фоновой отправки Telegram-уведомлений")
    finally:
        _dispatch_lock.release()


def _worker_loop() -> None:
    while not _worker_stop.wait(DISPATCH_INTERVAL_SECONDS):
        _safe_send_due()


def start_worker() -> None:
    """Запускает периодический воркер retry (идемпотентно)."""
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return
        _worker_stop.clear()
        _worker_thread = threading.Thread(
            target=_worker_loop,
            name="tg-notify-worker",
            daemon=True,
        )
        _worker_thread.start()


def stop_worker() -> None:
    """Останавливает воркер; ждёт завершения текущей итерации."""
    global _worker_thread
    with _worker_lock:
        _worker_stop.set()
        thread = _worker_thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
    with _worker_lock:
        if _worker_thread is thread:
            _worker_thread = None


def schedule_dispatch() -> None:
    """Ставит отправку в фоновый поток (не блокирует HTTP-запрос)."""
    try:
        _executor.submit(_safe_send_due)
    except RuntimeError:  # например, интерпретатор завершается
        logger.exception("Не удалось запланировать отправку уведомлений")