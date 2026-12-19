"""Тесты ведомости сдач: GET /api/v1/submissions."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.models.report import Report
from app.models.submission import StudentSubmission
from tests.conftest import GROUP_NAME

pytestmark = pytest.mark.unit


def _add_submission(
    db_session,
    *,
    work_id: int,
    student_id: int,
    status: str,
    submitted_at: datetime | None = None,
) -> StudentSubmission:
    submission = StudentSubmission(
        lab_work_id=work_id,
        student_id=student_id,
        status=status,
        submitted_at=submitted_at,
    )
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(submission)
    return submission


def _add_report(
    db_session,
    *,
    submission_id: int,
    version_number: int,
    file_name: str,
    file_size_bytes: int,
) -> Report:
    report = Report(
        submission_id=submission_id,
        version_number=version_number,
        file_path="submissions/%s/%s" % (submission_id, file_name),
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        file_mime_type="application/pdf",
        file_sha256="a" * 64,
    )
    db_session.add(report)
    db_session.commit()
    db_session.refresh(report)
    return report


def test_teacher_sees_roster_with_latest_report(
    client,
    db_session,
    teacher_user,
    student_user,
    make_user,
    make_work,
    auth_headers,
):
    work = make_work(order_num=201, title="Ведомость ЛР")
    second_student = make_user(
        email="student2@example.com",
        role="student",
        full_name="Второй Студент",
    )

    submitted = _add_submission(
        db_session,
        work_id=work.id,
        student_id=student_user.id,
        status="submitted",
        submitted_at=datetime.now(timezone.utc),
    )
    not_started = _add_submission(
        db_session,
        work_id=work.id,
        student_id=second_student.id,
        status="not_started",
    )
    _add_report(
        db_session,
        submission_id=submitted.id,
        version_number=1,
        file_name="report-v1.pdf",
        file_size_bytes=100,
    )
    _add_report(
        db_session,
        submission_id=submitted.id,
        version_number=2,
        file_name="report-v2.pdf",
        file_size_bytes=200,
    )

    response = client.get(
        "/api/v1/submissions?lab_id=%s" % work.id,
        headers=auth_headers(teacher_user),
    )

    assert response.status_code == 200, response.text
    items = response.json()
    assert len(items) == 2

    by_id = {item["id"]: item for item in items}
    submitted_item = by_id[submitted.id]
    assert submitted_item["student_name"] == "Тестовый Студент"
    assert submitted_item["group_name"] == GROUP_NAME
    assert submitted_item["lab_work_title"] == "Ведомость ЛР"
    assert submitted_item["status"] == "submitted"
    assert submitted_item["file_name"] == "report-v2.pdf"
    assert submitted_item["file_size_bytes"] == 200

    empty_item = by_id[not_started.id]
    assert empty_item["student_name"] == "Второй Студент"
    assert empty_item["status"] == "not_started"
    assert empty_item["file_name"] is None
    assert empty_item["file_size_bytes"] is None


def test_student_sees_only_own_submissions(
    client,
    db_session,
    student_user,
    make_user,
    make_work,
    auth_headers,
):
    work = make_work(order_num=202, title="Чужие сдачи не видны")
    other_student = make_user(
        email="student3@example.com",
        role="student",
        full_name="Другой Студент",
    )

    own = _add_submission(
        db_session,
        work_id=work.id,
        student_id=student_user.id,
        status="in_progress",
    )
    other = _add_submission(
        db_session,
        work_id=work.id,
        student_id=other_student.id,
        status="submitted",
    )

    response = client.get(
        "/api/v1/submissions?student_id=%s" % other_student.id,
        headers=auth_headers(student_user),
    )
    # Фильтр student_id доступен только преподавателю (матрица прав)
    assert response.status_code == 403, response.text

    # Без чужого фильтра студент видит только свои сдачи
    response = client.get("/api/v1/submissions", headers=auth_headers(student_user))
    assert response.status_code == 200, response.text
    ids = [item["id"] for item in response.json()]
    assert ids == [own.id]
    assert other.id not in ids


def test_teacher_filters_by_status_and_student(
    client,
    db_session,
    teacher_user,
    student_user,
    make_user,
    make_work,
    auth_headers,
):
    work = make_work(order_num=203, title="Фильтры ведомости")
    second_student = make_user(
        email="student4@example.com",
        role="student",
        full_name="Студент Для Фильтра",
    )

    accepted = _add_submission(
        db_session,
        work_id=work.id,
        student_id=student_user.id,
        status="accepted",
    )
    submitted = _add_submission(
        db_session,
        work_id=work.id,
        student_id=second_student.id,
        status="submitted",
    )

    by_status = client.get(
        "/api/v1/submissions?lab_id=%s&status=accepted" % work.id,
        headers=auth_headers(teacher_user),
    )
    assert by_status.status_code == 200, by_status.text
    assert [item["id"] for item in by_status.json()] == [accepted.id]

    by_student = client.get(
        "/api/v1/submissions?student_id=%s" % second_student.id,
        headers=auth_headers(teacher_user),
    )
    assert by_student.status_code == 200, by_student.text
    assert [item["id"] for item in by_student.json()] == [submitted.id]


def test_submissions_requires_auth(client):
    response = client.get("/api/v1/submissions")
    assert response.status_code == 401
