"""Интеграционные тесты 4.6.2: события уведомлений, получатели и права.

Проверяем границу 4.6.2: бизнес-события (upload / status / comment) должны
попадать в ``NotificationGateway`` с правильными получателями и не ломать
основную операцию при сбое уведомлений.
"""

from __future__ import annotations

import pytest

from app.models import NotificationLog, StudentSubmission
from app.services import notification_events, reports as reports_service

pytestmark = pytest.mark.unit

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"


class FakeStorage:
    """Подмена MinIO: объекты хранятся в памяти."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.removed: list[str] = []

    def ensure_bucket(self) -> None:
        pass

    def put_object(self, key: str, stream, length: int, content_type: str) -> None:
        self.objects[key] = stream.read()

    def remove_object(self, key: str) -> None:
        self.removed.append(key)
        self.objects.pop(key, None)

    def presigned_get_url(
        self,
        key: str,
        file_name: str,
        content_type: str,
        expires_seconds=None,
    ) -> str:
        return "http://fake-minio/%s?expires=%s" % (key, expires_seconds)


class RecordingGateway:
    """Fake-реализация 4.5.3: запоминает события, ничего не отправляет."""

    def __init__(self) -> None:
        self.new_submissions: list[notification_events.NewSubmissionEvent] = []
        self.status_changes: list[notification_events.StatusChangedEvent] = []
        self.comments: list[notification_events.NewCommentEvent] = []

    def notify_new_submission(self, db, event) -> None:
        self.new_submissions.append(event)

    def notify_status_changed(self, db, event) -> None:
        self.status_changes.append(event)

    def notify_new_comment(self, db, event) -> None:
        self.comments.append(event)


class FailingGateway:
    """Имитация недоступного сервиса уведомлений."""

    def notify_new_submission(self, db, event) -> None:
        raise RuntimeError("notification service unavailable")

    def notify_status_changed(self, db, event) -> None:
        raise RuntimeError("notification service unavailable")

    def notify_new_comment(self, db, event) -> None:
        raise RuntimeError("notification service unavailable")


@pytest.fixture
def fake_storage(monkeypatch) -> FakeStorage:
    storage = FakeStorage()
    monkeypatch.setattr(reports_service, "get_storage", lambda: storage)
    return storage


@pytest.fixture
def recording_gateway() -> RecordingGateway:
    previous = notification_events.get_notification_gateway()
    gateway = RecordingGateway()
    notification_events.set_notification_gateway(gateway)
    try:
        yield gateway
    finally:
        notification_events.set_notification_gateway(previous)


@pytest.fixture
def failing_gateway() -> None:
    previous = notification_events.get_notification_gateway()
    notification_events.set_notification_gateway(FailingGateway())
    try:
        yield
    finally:
        notification_events.set_notification_gateway(previous)


@pytest.fixture
def submission(db_session, student_user, make_work) -> StudentSubmission:
    work = make_work(order_num=1, title="ЛР №1: Интеграция модулей")
    item = StudentSubmission(
        lab_work_id=work.id,
        student_id=student_user.id,
        status="in_progress",
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)
    return item


@pytest.fixture
def submitted_submission(db_session, submission) -> StudentSubmission:
    submission.status = "submitted"
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(submission)
    return submission


def _link(db_session, user, chat_id: int) -> None:
    user.telegram_id = chat_id
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)


def _upload(client, headers, submission_id: int):
    return client.post(
        "/api/v1/submissions/%s/upload" % submission_id,
        headers=headers,
        files={"file": ("report.pdf", PDF_BYTES, "application/pdf")},
    )


def _change_status(client, headers, submission_id: int, status: str, comment: str | None = None):
    payload = {"status": status}
    if comment is not None:
        payload["comment_text"] = comment
    return client.patch(
        "/api/v1/submissions/%s/status" % submission_id,
        headers=headers,
        json=payload,
    )


def _add_comment(client, headers, submission_id: int, text: str):
    return client.post(
        "/api/v1/submissions/%s/comments" % submission_id,
        headers=headers,
        json={"text": text},
    )


def test_upload_emits_new_submission_event(
    client,
    auth_headers,
    student_user,
    teacher_user,
    submission,
    fake_storage,
    recording_gateway,
):
    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    assert len(recording_gateway.new_submissions) == 1

    event = recording_gateway.new_submissions[0]
    assert event.submission_id == submission.id
    assert event.student_id == student_user.id
    assert event.student_name == student_user.full_name
    assert event.group_name == "ВПР42"
    assert event.work_number == 1
    assert event.work_title == "ЛР №1: Интеграция модулей"
    assert event.file_name == "report.pdf"
    assert event.is_resubmission is False
    assert teacher_user.id in event.teacher_ids
    assert recording_gateway.status_changes == []
    assert recording_gateway.comments == []


def test_upload_after_needs_work_marks_resubmission(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submission,
    fake_storage,
    recording_gateway,
):
    submission.status = "needs_work"
    db_session.add(submission)
    db_session.commit()

    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    assert recording_gateway.new_submissions[0].is_resubmission is True


def test_status_accepted_emits_only_status_event(
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
    recording_gateway,
):
    response = _change_status(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "accepted",
        "Отличная работа",
    )

    assert response.status_code == 200, response.text
    assert len(recording_gateway.status_changes) == 1

    event = recording_gateway.status_changes[0]
    assert event.submission_id == submitted_submission.id
    assert event.student_id == student_user.id
    assert event.teacher_id == teacher_user.id
    assert event.from_status == "submitted"
    assert event.to_status == "accepted"
    assert event.comment_text == "Отличная работа"

    # Комментарий сохраняется в comments, но отдельное NEW_COMMENT не шлём.
    assert recording_gateway.comments == []


def test_status_needs_work_emits_rework_event(
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
    recording_gateway,
):
    response = _change_status(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "needs_work",
        "Исправьте оформление выводов",
    )

    assert response.status_code == 200, response.text
    assert len(recording_gateway.status_changes) == 1

    event = recording_gateway.status_changes[0]
    assert event.student_id == student_user.id
    assert event.to_status == "needs_work"
    assert event.comment_text == "Исправьте оформление выводов"
    assert recording_gateway.comments == []


def test_comment_emits_new_comment_event(
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
    recording_gateway,
):
    response = _add_comment(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "Проверьте вывод по второй задаче",
    )

    assert response.status_code == 201, response.text
    assert len(recording_gateway.comments) == 1

    event = recording_gateway.comments[0]
    assert event.submission_id == submitted_submission.id
    assert event.student_id == student_user.id
    assert event.teacher_id == teacher_user.id
    assert event.status == "submitted"
    assert event.comment_text == "Проверьте вывод по второй задаче"


def test_default_gateway_enqueues_pending_for_linked_teacher(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submission,
    fake_storage,
):
    _link(db_session, teacher_user, 1001)

    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    db_session.expire_all()

    logs = db_session.query(NotificationLog).all()
    assert len(logs) == 1

    log = logs[0]
    assert log.event_type == "NEW_SUBMISSION"
    assert log.recipient_id == teacher_user.id
    assert log.status == "pending"
    assert log.telegram_chat_id == 1001
    assert "Тестовый Студент" in log.message_text
    assert "ЛР №1" in log.message_text


def test_default_gateway_skips_when_teacher_has_no_telegram(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submission,
    fake_storage,
):
    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    db_session.expire_all()

    log = db_session.query(NotificationLog).one()
    assert log.event_type == "NEW_SUBMISSION"
    assert log.recipient_id == teacher_user.id
    assert log.status == "skipped"
    assert log.telegram_chat_id is None
    assert log.last_error == "telegram_not_linked"


def test_default_gateway_skips_when_notifications_disabled(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
):
    _link(db_session, student_user, 2002)
    student_user.notifications_enabled = False
    db_session.add(student_user)
    db_session.commit()

    response = _change_status(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "accepted",
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()

    log = db_session.query(NotificationLog).one()
    assert log.event_type == "STATUS_CHANGED_ACCEPTED"
    assert log.recipient_id == student_user.id
    assert log.status == "skipped"
    assert log.telegram_chat_id == 2002
    assert log.last_error == "notifications_disabled"


def test_status_event_goes_to_student_only(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
):
    _link(db_session, student_user, 2002)
    _link(db_session, teacher_user, 1001)

    response = _change_status(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "accepted",
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()

    logs = db_session.query(NotificationLog).all()
    assert len(logs) == 1
    assert logs[0].recipient_id == student_user.id
    assert logs[0].event_type == "STATUS_CHANGED_ACCEPTED"


def test_comment_event_goes_to_student(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    submitted_submission,
):
    _link(db_session, student_user, 2002)

    response = _add_comment(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "Комментарий для студента",
    )

    assert response.status_code == 201, response.text
    db_session.expire_all()

    log = db_session.query(NotificationLog).one()
    assert log.recipient_id == student_user.id
    assert log.event_type == "NEW_COMMENT"


def test_notification_failure_does_not_break_upload(
    client,
    auth_headers,
    student_user,
    submission,
    fake_storage,
    failing_gateway,
):
    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    assert response.json()["submission"]["status"] == "submitted"


def test_notification_failure_does_not_break_status_change(
    client,
    auth_headers,
    teacher_user,
    submitted_submission,
    failing_gateway,
):
    response = _change_status(
        client,
        auth_headers(teacher_user),
        submitted_submission.id,
        "accepted",
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted"


def test_forbidden_status_change_emits_no_event(
    db_session,
    client,
    auth_headers,
    student_user,
    submitted_submission,
):
    response = _change_status(
        client,
        auth_headers(student_user),
        submitted_submission.id,
        "accepted",
    )

    assert response.status_code == 403
    db_session.expire_all()
    assert db_session.query(NotificationLog).count() == 0


def test_inactive_teachers_are_not_recipients(
    db_session,
    client,
    auth_headers,
    student_user,
    teacher_user,
    make_user,
    submission,
    fake_storage,
    recording_gateway,
):
    inactive = make_user(
        email="inactive-teacher@example.com",
        role="teacher",
        full_name="Неактивный Преподаватель",
        is_active=False,
    )

    response = _upload(client, auth_headers(student_user), submission.id)

    assert response.status_code == 200, response.text
    event = recording_gateway.new_submissions[0]
    assert teacher_user.id in event.teacher_ids
    assert inactive.id not in event.teacher_ids
