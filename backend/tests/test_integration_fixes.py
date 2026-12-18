"""Тесты исправлений по итогам 4.6.1 / 4.6.2."""

from app.models import StudentSubmission
from tests.conftest import GROUP_NAME, TEST_PASSWORD


def _register(client, email, role="student", group_name=GROUP_NAME):
    return client.post("/api/v1/auth/register", json={
        "email": email,
        "password": TEST_PASSWORD,
        "full_name": "Новый Пользователь",
        "group_name": group_name,
        "role": role,
    })


def test_register_student_creates_submissions_for_existing_works(
    client, db_session, seed_roles, make_work
):
    work = make_work(order_num=301, title="Существующая работа")
    response = _register(client, "new.student@example.com")
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]

    submissions = db_session.query(StudentSubmission).filter_by(student_id=user_id).all()
    assert any(s.lab_work_id == work.id and s.status == "not_started" for s in submissions)


def test_register_teacher_does_not_create_submissions(client, db_session, seed_roles, make_work):
    make_work(order_num=302)
    response = _register(client, "new.teacher@example.com", role="teacher")
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]
    assert db_session.query(StudentSubmission).filter_by(student_id=user_id).count() == 0


def test_get_submission_detail(client, db_session, student_user, make_work, auth_headers):
    work = make_work(order_num=303)
    submission = StudentSubmission(
        lab_work_id=work.id, student_id=student_user.id, status="not_started"
    )
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(submission)

    response = client.get(
        "/api/v1/submissions/%s" % submission.id,
        headers=auth_headers(student_user),
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["id"] == submission.id
    assert data["status"] == "not_started"
    assert data["comments"] == []


def test_get_submission_detail_foreign_student_forbidden(
    client, db_session, student_user, make_user, make_work, auth_headers
):
    work = make_work(order_num=304)
    submission = StudentSubmission(
        lab_work_id=work.id, student_id=student_user.id, status="not_started"
    )
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(submission)

    other = make_user(email="other.detail@example.com", role="student")
    response = client.get(
        "/api/v1/submissions/%s" % submission.id,
        headers=auth_headers(other),
    )
    assert response.status_code == 403


def test_get_submission_detail_not_found(client, teacher_user, auth_headers):
    response = client.get(
        "/api/v1/submissions/999999",
        headers=auth_headers(teacher_user),
    )
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert body["detail"] == body["message"]


def test_teacher_sees_only_own_group_submissions(
    client, db_session, teacher_user, student_user, make_user, make_work, auth_headers
):
    own_work = make_work(order_num=305, group_name=GROUP_NAME)
    other_work = make_work(order_num=306, group_name="ВПР99")
    other_student = make_user(
        email="other.group@example.com", role="student", group_name="ВПР99"
    )

    own_sub = StudentSubmission(
        lab_work_id=own_work.id, student_id=student_user.id, status="not_started"
    )
    other_sub = StudentSubmission(
        lab_work_id=other_work.id, student_id=other_student.id, status="not_started"
    )
    db_session.add_all([own_sub, other_sub])
    db_session.commit()

    response = client.get("/api/v1/submissions", headers=auth_headers(teacher_user))
    assert response.status_code == 200, response.text
    ids = {item["id"] for item in response.json()}
    assert own_sub.id in ids
    assert other_sub.id not in ids


def test_error_format_unified(client):
    response = client.get("/api/v1/works")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "UNAUTHORIZED"
    assert body["detail"] == body["message"]