"""Интеграционный слой событий уведомлений (WBS 4.6.2).

Граница ответственности:

* **4.6.2 (этот модуль)** — когда, кому и какое событие отправить.
* **4.5.3** — как доставить сообщение в Telegram (Bot API, retry, очередь).

Бизнес-сервисы (``reports``, ``statuses``) формируют событие и передают его
в ``NotificationGateway``. Реализация по умолчанию складывает событие в
``notification_logs`` со статусом ``pending`` (или ``skipped``, если Telegram
не привязан / уведомления выключены). Когда 4.5.3 будет готова, достаточно
заменить gateway через ``set_notification_gateway()`` — бизнес-логика не
меняется.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from sqlalchemy.orm import Session

from app.bot.templates import (
    msg_new_comment,
    msg_new_submission,
    msg_status_accepted,
    msg_status_rework,
)
from app.models.notification import NotificationLog
from app.models.user import User

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))

STATUS_LABELS = {
    "not_started": "Не начата",
    "in_progress": "В работе",
    "submitted": "Сдана",
    "needs_work": "На доработке",
    "accepted": "Принята",
}


@dataclass(frozen=True, slots=True)
class NewSubmissionEvent:
    """Событие «студент загрузил/перезагрузил отчёт»."""

    submission_id: int
    student_id: int
    student_name: str
    group_name: str
    work_number: int
    work_title: str
    file_name: str
    submitted_at: datetime | None
    is_resubmission: bool
    teacher_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class StatusChangedEvent:
    """Событие «преподаватель принял работу / отправил на доработку»."""

    submission_id: int
    student_id: int
    work_number: int
    work_title: str
    from_status: str
    to_status: str
    comment_text: str | None
    teacher_id: int
    teacher_name: str


@dataclass(frozen=True, slots=True)
class NewCommentEvent:
    """Событие «преподаватель оставил комментарий к сдаче»."""

    submission_id: int
    student_id: int
    work_number: int
    work_title: str
    status: str
    comment_text: str
    teacher_id: int
    teacher_name: str


class NotificationGateway(Protocol):
    """Контракт между 4.6.2 и реализацией доставки (4.5.3)."""

    def notify_new_submission(self, db: Session, event: NewSubmissionEvent) -> None:
        ...

    def notify_status_changed(self, db: Session, event: StatusChangedEvent) -> None:
        ...

    def notify_new_comment(self, db: Session, event: NewCommentEvent) -> None:
        ...


def _format_msk(value: datetime | None) -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(MSK).strftime("%d.%m.%Y %H:%M")


def _get_recipient(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def _enqueue(
    db: Session,
    recipient: User | None,
    event_type: str,
    message_text: str,
    submission_id: int,
) -> NotificationLog | None:
    """Кладёт событие в журнал. Пропуск фиксируется как ``skipped``."""
    if recipient is None:
        return None

    chat_id = recipient.telegram_id
    enabled = bool(recipient.notifications_enabled)
    is_deliverable = bool(chat_id) and enabled

    log = NotificationLog(
        recipient_id=recipient.id,
        submission_id=submission_id,
        event_type=event_type,
        message_text=message_text,
        status="pending" if is_deliverable else "skipped",
        attempts=0,
        telegram_chat_id=chat_id,
        last_error=(
            None
            if is_deliverable
            else ("notifications_disabled" if chat_id else "telegram_not_linked")
        ),
    )
    db.add(log)
    return log


class DatabaseNotificationGateway:
    """Временная реализация: складывает события в ``notification_logs``.

    Этого достаточно, чтобы 4.6.2 была проверяема end-to-end. Реальная
    отправка/retry/очередь подключаются из 4.5.3.
    """

    def notify_new_submission(self, db: Session, event: NewSubmissionEvent) -> None:
        text = msg_new_submission(
            student_name=event.student_name,
            group_name=event.group_name,
            work_number=event.work_number,
            work_title=event.work_title,
            file_name=event.file_name,
            submitted_at=_format_msk(event.submitted_at),
            is_resubmission=event.is_resubmission,
        )
        if not event.teacher_ids:
            logger.warning(
                "NEW_SUBMISSION: нет активных преподавателей для сдачи id=%s",
                event.submission_id,
            )
        for teacher_id in event.teacher_ids:
            _enqueue(
                db,
                _get_recipient(db, teacher_id),
                "NEW_SUBMISSION",
                text,
                event.submission_id,
            )
        db.commit()

    def notify_status_changed(self, db: Session, event: StatusChangedEvent) -> None:
        if event.to_status == "accepted":
            event_type = "STATUS_CHANGED_ACCEPTED"
            text = msg_status_accepted(
                work_number=event.work_number,
                work_title=event.work_title,
                teacher_name=event.teacher_name,
                comment_text=event.comment_text,
            )
        elif event.to_status == "needs_work":
            event_type = "STATUS_CHANGED_REWORK"
            text = msg_status_rework(
                work_number=event.work_number,
                work_title=event.work_title,
                teacher_name=event.teacher_name,
                comment_text=event.comment_text or "",
            )
        else:
            return

        _enqueue(
            db,
            _get_recipient(db, event.student_id),
            event_type,
            text,
            event.submission_id,
        )
        db.commit()

    def notify_new_comment(self, db: Session, event: NewCommentEvent) -> None:
        text = msg_new_comment(
            work_number=event.work_number,
            work_title=event.work_title,
            teacher_name=event.teacher_name,
            status_label=STATUS_LABELS.get(event.status, event.status),
            comment_text=event.comment_text,
        )
        _enqueue(
            db,
            _get_recipient(db, event.student_id),
            "NEW_COMMENT",
            text,
            event.submission_id,
        )
        db.commit()


_default_gateway: NotificationGateway = DatabaseNotificationGateway()


def get_notification_gateway() -> NotificationGateway:
    """Текущая реализация доставки. В тестах/4.5.3 подменяется."""
    return _default_gateway


def set_notification_gateway(gateway: NotificationGateway | None) -> None:
    """Подменить реализацию (4.5.3, тестовый fake). ``None`` — вернуть default."""
    global _default_gateway
    _default_gateway = gateway or DatabaseNotificationGateway()


__all__ = [
    "DatabaseNotificationGateway",
    "NewCommentEvent",
    "NewSubmissionEvent",
    "NotificationGateway",
    "STATUS_LABELS",
    "StatusChangedEvent",
    "get_notification_gateway",
    "set_notification_gateway",
]
