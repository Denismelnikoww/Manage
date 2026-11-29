"""Тесты Telegram-модуля и доставки уведомлений (WBS 4.5.3)."""

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import app
from app.models import Comment, LabWork, NotificationLog, Role, StudentSubmission, TelegramAuthToken, User
from app.services import notification_events, notifications, statuses as statuses_service

TEST_DATABASE_URL = "sqlite:///:memory:"
test_engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
Base.metadata.create_all(bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(notifications, "schedule_dispatch", lambda: None)
    monkeypatch.setattr(settings, "TELEGRAM_SERVICE_TOKEN", "test-service-token")
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "test-bot-token")
    notification_events.set_notification_gateway(notifications.TelegramNotificationGateway())
    yield
    notification_events.set_notification_gateway(None)
    if previous is not None:
        app.dependency_overrides[get_db] = previous
    else:
        app.dependency_overrides.pop(get_db, None)


def _seed():
    db = TestingSessionLocal()
    try:
        if db.query(User).filter(User.id == 1).first() is not None:
            return
        db.add_all([
            Role(id=1, code="student", title="Студент"),
            Role(id=2, code="teacher", title="Преподаватель"),
        ])
        db.flush()
        db.add_all([
            User(id=1, email="s1@example.com", hashed_password="x", full_name="Студент Один",
                 group_name="ВПР42", role_id=1, is_active=True, telegram_id=111),
            User(id=2, email="t1@example.com", hashed_password="x", full_name="Преподаватель Один",
                 group_name="ВПР42", role_id=2, is_active=True, telegram_id=222),
            User(id=3, email="s2@example.com", hashed_password="x", full_name="Студент Два",
                 group_name="ВПР42", role_id=1, is_active=True, telegram_id=None),
        ])
        deadline = datetime.now(timezone.utc) + timedelta(days=30)
        for lab_id in (1, 2, 3):
            db.add(LabWork(id=lab_id, order_num=lab_id, title="ЛР %s" % lab_id,
                           description="Описание", deadline=deadline, group_name="ВПР42", is_deleted=False))
        db.flush()
        db.add_all([
            StudentSubmission(id=1, lab_work_id=1, student_id=1, status="not_started"),
            StudentSubmission(id=2, lab_work_id=1, student_id=3, status="not_started"),
            StudentSubmission(id=3, lab_work_id=2, student_id=1, status="submitted"),
        ])
        db.commit()
    finally:
        db.close()


_seed()


def headers(user_id: int, role: str) -> dict:
    token, _ = create_access_token(subject=str(user_id), extra={"role": role})
    return {"Authorization": "Bearer %s" % token}


def db_session():
    return TestingSessionLocal()


# ----------------------------- API привязки --------------------------------- #

def test_link_token_requires_auth():
    assert client.post("/api/v1/telegram/link-token").status_code == 401


def test_link_token_returns_link_and_saves_token():
    response = client.post("/api/v1/telegram/link-token", headers=headers(1, "student"))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["link_url"].startswith("https://t.me/")
    assert data["token"] in data["link_url"]

    db = db_session()
    try:
        record = db.query(TelegramAuthToken).filter(TelegramAuthToken.token == data["token"]).first()
        assert record is not None and record.user_id == 1 and record.is_used is False
    finally:
        db.close()


def test_link_token_invalidates_previous():
    first = client.post("/api/v1/telegram/link-token", headers=headers(1, "student")).json()
    second = client.post("/api/v1/telegram/link-token", headers=headers(1, "student")).json()
    db = db_session()
    try:
        assert db.query(TelegramAuthToken).filter(TelegramAuthToken.token == first["token"]).first().is_used is True
        assert db.query(TelegramAuthToken).filter(TelegramAuthToken.token == second["token"]).first().is_used is False
    finally:
        db.close()


def _create_token(user_id: int, expires_delta: timedelta = timedelta(minutes=10)) -> str:
    db = db_session()
    try:
        token = uuid.uuid4().hex
        db.add(TelegramAuthToken(user_id=user_id, token=token,
                                 expires_at=datetime.now(timezone.utc) + expires_delta, is_used=False))
        db.commit()
        return token
    finally:
        db.close()


def test_internal_bind_success():
    token = _create_token(1)
    response = client.post(
        "/api/v1/telegram/internal/bind",
        json={"token": token, "chat_id": 999888, "telegram_username": "student_one"},
        headers={"X-Service-Token": "test-service-token"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["telegram_id"] == 999888

    db = db_session()
    try:
        assert db.query(TelegramAuthToken).filter(TelegramAuthToken.token == token).first().is_used is True
        user = db.get(User, 1)
        assert user.telegram_id == 999888 and user.telegram_username == "student_one"
    finally:
        db.close()


def test_internal_bind_wrong_service_token():
    token = _create_token(1)
    response = client.post("/api/v1/telegram/internal/bind",
                           json={"token": token, "chat_id": 1},
                           headers={"X-Service-Token": "wrong"})
    assert response.status_code == 403


def test_internal_bind_expired_token():
    token = _create_token(1, expires_delta=timedelta(minutes=-1))
    response = client.post("/api/v1/telegram/internal/bind",
                           json={"token": token, "chat_id": 1},
                           headers={"X-Service-Token": "test-service-token"})
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_TOKEN"


def test_internal_bind_used_token():
    token = _create_token(1)
    payload = {"token": token, "chat_id": 5}
    assert client.post("/api/v1/telegram/internal/bind", json=payload,
                       headers={"X-Service-Token": "test-service-token"}).status_code == 200
    assert client.post("/api/v1/telegram/internal/bind", json=payload,
                       headers={"X-Service-Token": "test-service-token"}).status_code == 400


def test_internal_bind_rebinds_chat_from_other_user():
    db = db_session()
    try:
        db.get(User, 1).telegram_id = 777001
        db.commit()
    finally:
        db.close()

    token = _create_token(3)
    response = client.post("/api/v1/telegram/internal/bind",
                           json={"token": token, "chat_id": 777001},
                           headers={"X-Service-Token": "test-service-token"})
    assert response.status_code == 200, response.text

    db = db_session()
    try:
        assert db.get(User, 1).telegram_id is None
        assert db.get(User, 3).telegram_id == 777001
        db.get(User, 3).telegram_id = None
        db.commit()
    finally:
        db.close()


def test_unlink_clears_telegram():
    response = client.delete("/api/v1/telegram/unlink", headers=headers(1, "student"))
    assert response.status_code == 204


def test_unlink_invalidates_pending_link_token():
    link = client.post("/api/v1/telegram/link-token", headers=headers(1, "student")).json()
    assert client.delete("/api/v1/telegram/unlink", headers=headers(1, "student")).status_code == 204

    response = client.post(
        "/api/v1/telegram/internal/bind",
        json={"token": link["token"], "chat_id": 555666},
        headers={"X-Service-Token": "test-service-token"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_TOKEN"


# --------------------------- gateway / журнал ------------------------------- #

def test_gateway_new_submission_pending_for_teacher():
    db = db_session()
    try:
        event = notification_events.NewSubmissionEvent(
            submission_id=1, student_id=1, student_name="Студент Один",
            group_name="ВПР42", work_number=1, work_title="ЛР 1",
            file_name="report.pdf", submitted_at=datetime.now(timezone.utc),
            is_resubmission=False, teacher_ids=(2,),
        )
        notification_events.get_notification_gateway().notify_new_submission(db, event)
        logs = db.query(NotificationLog).filter(NotificationLog.event_type == "NEW_SUBMISSION").all()
        assert len(logs) == 1
        assert logs[0].recipient_id == 2
        assert logs[0].status == "pending"
        assert logs[0].telegram_chat_id == 222
    finally:
        db.close()


def test_gateway_skips_teacher_without_telegram():
    db = db_session()
    try:
        db.get(User, 2).telegram_id = None
        db.commit()
        event = notification_events.NewSubmissionEvent(
            submission_id=1, student_id=1, student_name="Студент",
            group_name="ВПР42", work_number=1, work_title="ЛР 1",
            file_name="report.pdf", submitted_at=None,
            is_resubmission=True, teacher_ids=(2,),
        )
        notification_events.get_notification_gateway().notify_new_submission(db, event)
        log = db.query(NotificationLog).filter(NotificationLog.event_type == "NEW_SUBMISSION").order_by(
            NotificationLog.id.desc()).first()
        assert log.status == "skipped"

        # восстанавливаем chat_id для следующих тестов
        db.get(User, 2).telegram_id = 222
        db.commit()
    finally:
        db.close()


def test_gateway_status_accepted_for_student():
    db = db_session()
    try:
        # предыдущий тест unlink мог очистить привязку — восстанавливаем
        db.get(User, 1).telegram_id = 111
        db.commit()
        event = notification_events.StatusChangedEvent(
            submission_id=3, student_id=1, work_number=2, work_title="ЛР 2",
            from_status="submitted", to_status="accepted", comment_text=None,
            teacher_id=2, teacher_name="Преподаватель Один",
        )
        notification_events.get_notification_gateway().notify_status_changed(db, event)
        log = db.query(NotificationLog).filter(
            NotificationLog.event_type == "STATUS_CHANGED_ACCEPTED").order_by(
            NotificationLog.id.desc()).first()
        assert log is not None
        assert log.recipient_id == 1
        assert log.status == "pending"
    finally:
        db.close()


def test_gateway_new_comment_for_student():
    db = db_session()
    try:
        db.get(User, 1).telegram_id = 111
        db.commit()
        event = notification_events.NewCommentEvent(
            submission_id=3, student_id=1, work_number=2, work_title="ЛР 2",
            status="submitted", comment_text="Исправьте раздел 3",
            teacher_id=2, teacher_name="Преподаватель Один",
        )
        notification_events.get_notification_gateway().notify_new_comment(db, event)
        log = db.query(NotificationLog).filter(
            NotificationLog.event_type == "NEW_COMMENT").order_by(NotificationLog.id.desc()).first()
        assert log is not None and log.status == "pending"
    finally:
        db.close()


def test_status_change_to_needs_work_sends_single_event():
    db = db_session()
    try:
        teacher = db.get(User, 2)
        submission = db.get(StudentSubmission, 3)
        last = db.query(NotificationLog).order_by(NotificationLog.id.desc()).first()
        baseline = last.id if last else 0

        statuses_service.change_submission_status(
            db, teacher, submission, "needs_work", "Исправьте выводы в разделе 3")

        logs = (db.query(NotificationLog)
                .filter(NotificationLog.id > baseline)
                .order_by(NotificationLog.id.asc()).all())
        events = [log.event_type for log in logs]
        assert "STATUS_CHANGED_REWORK" in events
        assert "NEW_COMMENT" not in events
        comments = db.query(Comment).filter(Comment.submission_id == 3).all()
        assert len(comments) == 1
    finally:
        db.close()


# ------------------------------- отправка ---------------------------------- #

def _make_log(chat_id=222, status="pending"):
    db = db_session()
    try:
        log = NotificationLog(recipient_id=2, submission_id=3, event_type="NEW_COMMENT",
                              message_text="<b>test</b>", status=status, attempts=0,
                              telegram_chat_id=chat_id)
        db.add(log)
        db.commit()
        db.refresh(log)
        return log.id
    finally:
        db.close()


def test_process_notification_success(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (True, None, None))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "sent" and log.attempts == 1 and log.sent_at is not None
    finally:
        db.close()


def test_process_notification_temporary_error_schedules_retry(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (False, "503: down", None))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "retrying" and log.attempts == 1 and log.next_retry_at is not None
    finally:
        db.close()


def test_process_notification_429_uses_retry_after(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (False, "429: too many", 7))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        next_retry = log.next_retry_at
        if next_retry.tzinfo is None:
            next_retry = next_retry.replace(tzinfo=timezone.utc)
        delta = next_retry - datetime.now(timezone.utc)
        assert log.status == "retrying"
        assert 5 <= delta.total_seconds() <= 12
    finally:
        db.close()


def test_process_notification_permanent_error_fails(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message",
                        lambda *a, **k: (False, "403: bot was blocked", None))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "failed" and log.next_retry_at is None
    finally:
        db.close()


def test_process_notification_fails_after_max_attempts(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (False, "503: down", None))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        for _ in range(notifications.MAX_ATTEMPTS):
            log.status = "pending"
            log.next_retry_at = None
            notifications.process_notification(db, log)
        assert log.status == "failed"
        assert log.attempts == notifications.MAX_ATTEMPTS
    finally:
        db.close()


def test_skipped_without_bot_token(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "")
    log_id = _make_log()
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "skipped"
    finally:
        db.close()


def test_process_notification_skips_after_unlink(monkeypatch):
    log_id = _make_log(chat_id=222)
    db = db_session()
    try:
        db.get(User, 2).telegram_id = None
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(
        notifications,
        "_send_telegram_message",
        lambda *a, **k: pytest.fail("нельзя отправлять после отвязки Telegram"),
    )
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "skipped"
        assert log.attempts == 0
    finally:
        db.get(User, 2).telegram_id = 222
        db.commit()
        db.close()


def test_process_notification_skips_when_notifications_disabled(monkeypatch):
    log_id = _make_log(chat_id=222)
    db = db_session()
    try:
        db.get(User, 2).notifications_enabled = False
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(
        notifications,
        "_send_telegram_message",
        lambda *a, **k: pytest.fail("нельзя отправлять при выключенных уведомлениях"),
    )
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "skipped"
        assert log.attempts == 0
    finally:
        db.get(User, 2).notifications_enabled = True
        db.commit()
        db.close()


def test_send_due_notifications_processes_retry(monkeypatch):
    db = db_session()
    try:
        db.get(User, 2).telegram_id = 222
        db.get(User, 2).notifications_enabled = True
        log = NotificationLog(
            recipient_id=2,
            submission_id=3,
            event_type="NEW_COMMENT",
            message_text="<b>retry</b>",
            status="retrying",
            attempts=1,
            telegram_chat_id=222,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        log_id = log.id
    finally:
        db.close()

    monkeypatch.setattr(notifications, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (True, None, None))

    assert notifications.send_due_notifications(limit=10) >= 1

    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        assert log.status == "sent"
        assert log.sent_at is not None
    finally:
        db.close()


def test_worker_periodically_dispatches(monkeypatch):
    called = threading.Event()
    monkeypatch.setattr(notifications, "_safe_send_due", called.set)
    monkeypatch.setattr(notifications, "DISPATCH_INTERVAL_SECONDS", 0.05)

    notifications.start_worker()
    try:
        assert called.wait(timeout=2)
    finally:
        notifications.stop_worker()


def test_retry_backoff_sequence(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", lambda *a, **k: (False, "503: down", None))
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        for expected_delay in (5, 15, 45):
            log.status = "pending"
            log.next_retry_at = None
            notifications.process_notification(db, log)
            assert log.status == "retrying"
            next_retry = log.next_retry_at
            if next_retry.tzinfo is None:
                next_retry = next_retry.replace(tzinfo=timezone.utc)
            delta = (next_retry - datetime.now(timezone.utc)).total_seconds()
            assert expected_delay - 1 <= delta <= expected_delay + 2

        log.status = "pending"
        log.next_retry_at = None
        notifications.process_notification(db, log)
        assert log.status == "failed"
    finally:
        db.close()


# ---------------------- дополнительные негативные сценарии ----------------- #

def test_process_notification_400_chat_not_found_fails(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(
        notifications,
        "_send_telegram_message",
        lambda *a, **k: (False, "400: Bad Request: chat not found", None),
    )
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "failed"
        assert log.attempts == 1
        assert log.next_retry_at is None
        assert "chat not found" in (log.last_error or "").lower()
    finally:
        db.close()


def test_process_notification_network_timeout_schedules_retry(monkeypatch):
    log_id = _make_log()
    monkeypatch.setattr(
        notifications,
        "_send_telegram_message",
        lambda *a, **k: (False, "network: timed out", None),
    )
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "retrying"
        assert log.attempts == 1
        next_retry = log.next_retry_at
        if next_retry.tzinfo is None:
            next_retry = next_retry.replace(tzinfo=timezone.utc)
        delta = (next_retry - datetime.now(timezone.utc)).total_seconds()
        assert 4 <= delta <= 7
    finally:
        db.close()


def test_process_notification_html_parse_fallback_to_plain_text(monkeypatch):
    calls = []

    def fake_send(chat_id, text, parse_mode="HTML"):
        calls.append(parse_mode)
        if parse_mode == "HTML":
            return False, "400: Bad Request: can't parse entities: unexpected end tag", None
        return True, None, None

    log_id = _make_log()
    monkeypatch.setattr(notifications, "_send_telegram_message", fake_send)
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "sent"
        assert log.attempts == 1
        assert calls == ["HTML", None]
    finally:
        db.close()


def test_process_notification_skips_without_chat_id(monkeypatch):
    log_id = _make_log(chat_id=None)
    monkeypatch.setattr(
        notifications,
        "_send_telegram_message",
        lambda *a, **k: pytest.fail("нельзя отправлять без chat_id"),
    )
    db = db_session()
    try:
        log = db.get(NotificationLog, log_id)
        notifications.process_notification(db, log)
        assert log.status == "skipped"
        assert log.attempts == 0
        assert "не привязан" in (log.last_error or "").lower()
    finally:
        db.close()
