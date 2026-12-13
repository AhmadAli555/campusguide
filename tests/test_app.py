# tests for CampusGuide - run with:  pytest
import sys, os
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import db
import app as appmod

TUESDAY_10AM = datetime(2026, 12, 15, 10, 0, tzinfo=ZoneInfo("Asia/Karachi"))
SUNDAY_10AM = datetime(2026, 12, 13, 10, 0, tzinfo=ZoneInfo("Asia/Karachi"))
counter = [0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A fresh empty database for every test, with the clock set to Tuesday 10:00.
    This client is NOT signed in (use new_student() to get a signed-in student)."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr(appmod, "now_local", lambda: TUESDAY_10AM)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    appmod.app.config["TESTING"] = True
    return appmod.app.test_client()


def new_student(email=None):
    """A browser where a student has signed in with a university email."""
    if email is None:
        counter[0] += 1
        email = "BSEE26%03d@itu.edu.pk" % counter[0]
    c = appmod.app.test_client()
    assert c.post("/api/student-login", json={"email": email}).status_code == 200
    return c


def login(client, username="staff1", password="staff123"):
    return client.post("/api/login", json={"username": username, "password": password})


def join(c, service_id=1):
    return c.post("/api/services/%d/join" % service_id)


# ---------- student sign in ----------

def test_pages_need_student_sign_in(client):
    r = client.get("/")
    assert r.status_code == 302 and "/signin" in r.headers["Location"]
    assert client.get("/service/1").status_code == 302
    assert client.get("/api/services").status_code == 401
    assert client.get("/signin").status_code == 200
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("email", [
    "BSEE26017@itu.edu.pk", "bsee26017@itu.edu.pk", "  BSEE26017@ITU.EDU.PK "])
def test_good_university_emails(client, email):
    r = client.post("/api/student-login", json={"email": email})
    assert r.status_code == 200 and r.get_json()["roll"] == "BSEE26017"
    assert client.get("/api/services").status_code == 200


@pytest.mark.parametrize("email", [
    "", "BSEE26017@gmail.com", "BSEE26017@itu.edu.pk.evil.com", "hello@itu.edu.pk",
    "@itu.edu.pk", "BSEE26017", "BSEE26017@@itu.edu.pk", "x@itu.edu.pk"])
def test_bad_emails_are_rejected(client, email):
    assert client.post("/api/student-login", json={"email": email}).status_code == 400
    assert client.get("/api/services").status_code == 401


def test_sign_in_goes_back_to_the_page_student_wanted(client):
    assert "next=/service/2" in client.get("/service/2").headers["Location"]
    assert client.get("/signin?next=//evil.com").status_code == 200   # unsafe link is ignored


def test_logout_removes_student_access(client):
    s = new_student()
    assert s.get("/api/services").status_code == 200
    s.post("/api/logout")
    assert s.get("/api/services").status_code == 401


# ---------- student side ----------

def test_list_and_search_services(client):
    s = new_student()
    assert len(s.get("/api/services").get_json()) == 4
    found = s.get("/api/services?q=transcript").get_json()
    assert len(found) == 1 and found[0]["office"] == "Examination Office"
    assert s.get("/api/services?q=zzzz").get_json() == []


def test_student_portal_service_exists(client):
    s = new_student()
    found = s.get("/api/services?q=password").get_json()
    assert len(found) == 1 and found[0]["name"] == "Student Portal Help"
    assert "Student ID card" in found[0]["what_to_bring"]


def test_service_has_checklist_and_hours(client):
    d = new_student().get("/api/services/1").get_json()
    assert "CNIC copy" in d["what_to_bring"]
    assert d["open_time"] == "09:00" and d["is_open"] is True


def test_guide_has_portal_option(client):
    data = new_student().get("/api/guide").get_json()
    assert "email" in data["contact"]
    labels = [o["label"] for o in data["tree"]["options"]]
    assert "Student portal or login problem" in labels
    portal = [o for o in data["tree"]["options"] if o["label"].startswith("Student portal")][0]
    assert portal["next"]["options"][0]["service_id"] is not None


def test_join_gives_ticket_numbers_in_order(client):
    first = join(new_student())
    assert first.status_code == 201 and first.get_json()["number"] == 1
    assert join(new_student()).get_json()["number"] == 2


def test_cannot_join_without_student_email(client):
    assert join(client).status_code == 401


def test_same_student_cannot_join_twice(client):
    a = new_student("BSEE26001@itu.edu.pk")
    assert join(a).status_code == 201
    assert join(a).status_code == 409
    b = new_student("BSEE26001@itu.edu.pk")           # same student, other phone
    assert join(b).status_code == 409
    assert join(b, 2).status_code == 201             # but another office is fine


def test_cannot_join_when_closed(client, monkeypatch):
    monkeypatch.setattr(appmod, "now_local", lambda: SUNDAY_10AM)
    assert join(new_student()).status_code == 400


def test_demo_mode_ignores_hours(client, monkeypatch):
    monkeypatch.setattr(appmod, "now_local", lambda: SUNDAY_10AM)
    monkeypatch.setenv("DEMO_MODE", "1")
    assert join(new_student()).status_code == 201


def test_ticket_status_and_wait_time(client):
    join(new_student())
    s = new_student()
    token = join(s).get_json()["token"]
    t = s.get("/api/tickets/" + token).get_json()
    assert t["status"] == "waiting" and t["people_ahead"] == 1
    assert t["wait_minutes"] == 8                   # 1 person x 8 minutes
    assert "email" not in str(t).lower()            # nothing private on the ticket


def test_unknown_ticket_is_404(client):
    assert new_student().get("/api/tickets/nope").status_code == 404


def test_cancel_ticket_and_join_again(client):
    s = new_student()
    token = join(s).get_json()["token"]
    assert s.post("/api/tickets/%s/cancel" % token).status_code == 200
    assert s.get("/api/tickets/" + token).get_json()["status"] == "cancelled"
    assert s.post("/api/tickets/%s/cancel" % token).status_code == 400
    assert join(s).status_code == 201


# ---------- staff login and permissions ----------

def test_wrong_password_rejected(client):
    assert login(client, password="wrong").status_code == 401


def test_username_is_not_case_sensitive(client):
    assert login(client, "Staff1 ").status_code == 200


def test_passwords_are_hashed(client):
    row = db.query("SELECT password_hash FROM users WHERE username='staff1'", one=True)
    assert "staff123" not in row["password_hash"]


def test_password_from_environment_fixes_old_database(client, monkeypatch):
    # an old database made with the default passwords is reused on the server...
    assert login(client, "staff1", "mypass99").status_code == 401
    # ...but now the passwords set in the environment are used
    monkeypatch.setenv("STAFF_PASSWORD", "mypass99")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass99")
    db.init_db()
    assert login(client, "staff1", "mypass99").status_code == 200
    assert login(client, "staff4", "mypass99").status_code == 200
    assert login(appmod.app.test_client(), "admin", "adminpass99").status_code == 200
    assert login(appmod.app.test_client(), "staff1", "staff123").status_code == 401


def test_old_database_gets_upgraded(client, tmp_path, monkeypatch):
    import sqlite3
    old = str(tmp_path / "old.db")
    conn = sqlite3.connect(old)
    conn.executescript(db.SCHEMA.replace("student_email TEXT NOT NULL DEFAULT '',", ""))
    conn.commit(); conn.close()
    monkeypatch.setattr(db, "DB_PATH", old)
    db.init_db()                                     # must add the new column and the portal service
    assert db.query("SELECT COUNT(*) AS c FROM services", one=True)["c"] == 4
    assert "student_email" in [r["name"] for r in db.query("PRAGMA table_info(tickets)")]


def test_visitors_cannot_use_staff_api(client):
    assert client.post("/api/staff/services/1/call-next").status_code == 401
    assert client.get("/api/staff/services").status_code == 401
    assert new_student().post("/api/staff/services/1/call-next").status_code == 401


def test_staff_page_redirects_when_not_logged_in(client):
    assert client.get("/staff").status_code == 302
    assert client.get("/admin").status_code == 302
    assert new_student().get("/admin").status_code == 302


# ---------- staff work ----------

def test_staff_call_finish_flow(client):
    join(new_student()); join(new_student())
    login(client)
    called = client.post("/api/staff/services/1/call-next").get_json()
    assert called["number"] == 1
    assert client.post("/api/staff/services/1/call-next").status_code == 400   # finish first
    assert client.post("/api/staff/tickets/%d/finish" % called["id"]).status_code == 200
    assert client.post("/api/staff/services/1/call-next").get_json()["number"] == 2


def test_staff_sees_roll_numbers(client):
    join(new_student("BSEE26017@itu.edu.pk"))
    login(client)
    q = client.get("/api/staff/services/1/queue").get_json()
    assert q["waiting"][0]["roll"] == "BSEE26017"


def test_staff_mark_missed(client):
    join(new_student())
    login(client)
    called = client.post("/api/staff/services/1/call-next").get_json()
    assert client.post("/api/staff/tickets/%d/missed" % called["id"]).status_code == 200
    assert db.query("SELECT status FROM tickets WHERE id=?", (called["id"],), one=True)["status"] == "missed"


def test_call_next_with_empty_line(client):
    login(client)
    assert client.post("/api/staff/services/1/call-next").status_code == 400


def test_staff_cannot_manage_other_office(client):
    login(client)                                   # staff1 works for service 1
    assert client.post("/api/staff/services/2/call-next").status_code == 403
    assert client.get("/api/staff/services/2/queue").status_code == 403


def test_portal_staff_can_run_portal_queue(client):
    join(new_student(), 4)
    login(client, "staff4")
    assert client.post("/api/staff/services/4/call-next").status_code == 200


def test_pause_blocks_joining(client):
    login(client)
    assert client.post("/api/staff/services/1/pause", json={"paused": True}).status_code == 200
    assert join(new_student()).status_code == 400
    client.post("/api/staff/services/1/pause", json={"paused": False})
    assert join(new_student()).status_code == 201


def test_ticket_in_service_shows_status(client):
    student = new_student()
    token = join(student).get_json()["token"]
    login(client)
    client.post("/api/staff/services/1/call-next")
    assert student.get("/api/tickets/" + token).get_json()["status"] == "in_service"


# ---------- admin ----------

def good_service(**changes):
    data = {"name": "Library Card", "office": "Library", "location": "Library, Room 1",
            "open_time": "08:00", "close_time": "13:00", "avg_minutes": 4,
            "what_to_bring": "Student ID\nTwo photos", "description": "x", "keywords": "library"}
    data.update(changes)
    return data


def test_staff_cannot_use_admin_api(client):
    login(client)
    assert client.post("/api/admin/services", json=good_service()).status_code == 403
    assert client.get("/api/admin/staff").status_code == 403


def test_admin_adds_and_updates_service(client):
    login(client, "admin", "admin123")
    r = client.post("/api/admin/services", json=good_service())
    assert r.status_code == 201
    new_id = r.get_json()["id"]
    assert client.put("/api/admin/services/%d" % new_id, json=good_service(office="Main Library")).status_code == 200
    assert client.get("/api/services/%d" % new_id).get_json()["office"] == "Main Library"


@pytest.mark.parametrize("bad", [
    {"open_time": "9am"}, {"avg_minutes": "abc"}, {"name": ""},
    {"open_time": "15:00", "close_time": "09:00"}, {"avg_minutes": 500}])
def test_admin_service_validation(client, bad):
    login(client, "admin", "admin123")
    assert client.post("/api/admin/services", json=good_service(**bad)).status_code == 400


def test_admin_creates_staff_who_can_log_in(client):
    login(client, "admin", "admin123")
    r = client.post("/api/admin/staff", json={"username": "newstaff", "password": "secret1", "service_id": 2})
    assert r.status_code == 201
    assert client.post("/api/admin/staff", json={"username": "newstaff", "password": "secret1", "service_id": 2}).status_code == 409
    assert client.post("/api/admin/staff", json={"username": "ab", "password": "secret1", "service_id": 2}).status_code == 400
    assert login(appmod.app.test_client(), "newstaff", "secret1").status_code == 200


# ---------- pages ----------

def test_pages_load_for_students(client):
    s = new_student()
    for url in ["/", "/guide", "/service/1", "/service/4", "/login", "/health", "/qr/1.png"]:
        assert s.get(url).status_code == 200, url
    assert s.get("/service/999").status_code == 404
