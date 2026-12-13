# app.py - main Flask file for CampusGuide (routes, API and login)
import io
import os
import re
import secrets
import sqlite3
import logging
from datetime import datetime
from functools import wraps
from urllib.parse import quote
from zoneinfo import ZoneInfo

import qrcode
from flask import (Flask, jsonify, request, session, render_template,
                   redirect, send_file, abort)
from werkzeug.security import check_password_hash, generate_password_hash

import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("campusguide")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"      # helps against CSRF
if os.environ.get("RENDER"):                       # only true on the live server
    app.config["SESSION_COOKIE_SECURE"] = True

TIMEZONE = os.environ.get("TZ_NAME", "Asia/Karachi")

# Students must sign in with their university email, like BSEE26017@itu.edu.pk
ALLOWED_DOMAIN = os.environ.get("ALLOWED_EMAIL_DOMAIN", "itu.edu.pk").lower()
EMAIL_RE = re.compile(r"^[a-z]{2,10}\d{4,6}@" + re.escape(ALLOWED_DOMAIN) + "$")

# shown when the guide cannot decide the office
CONTACT = {
    "office": "Student Help Desk",
    "location": "Admin Block, Reception",
    "email": "helpdesk@example.edu.pk",
    "phone": "042-1234567 (ext. 100)",
}

# The question guide. Each option either goes to another question ("next")
# or ends with a service slug ("service"). None means "we are not sure".
GUIDE = {
    "question": "What is your problem about?",
    "options": [
        {"label": "Papers, marks or degree", "next": {
            "question": "Which one do you need?",
            "options": [
                {"label": "An official transcript", "service": "transcript"},
                {"label": "Something else (degree, result card...)", "service": None}]}},
        {"label": "Money or fees", "next": {
            "question": "What exactly is the problem?",
            "options": [
                {"label": "I need a fee voucher or there is a mistake in my fee", "service": "fees"},
                {"label": "Scholarship or refund", "service": None}]}},
        {"label": "My student card", "next": {
            "question": "What happened to your card?",
            "options": [
                {"label": "I lost it or I need a new one", "service": "idcard"},
                {"label": "It is damaged or not working", "service": "idcard"}]}},
        {"label": "Student portal or login problem", "next": {
            "question": "What is the problem?",
            "options": [
                {"label": "I cannot log in or I forgot my password", "service": "portal"},
                {"label": "Wrong information or course registration problem", "service": "portal"}]}},
        {"label": "None of these", "service": None},
    ],
}

db.init_db()


# ---------------------------------------------------------------- helpers

def now_local():
    return datetime.now(ZoneInfo(TIMEZONE))


def today():
    return now_local().strftime("%Y-%m-%d")


def now_text():
    return now_local().strftime("%Y-%m-%d %H:%M:%S")


def office_status(service):
    """Returns (is_open, message). DEMO_MODE=1 ignores office hours for the class demo."""
    if service["queue_paused"]:
        return False, "The queue is paused by the staff"
    if os.environ.get("DEMO_MODE") == "1":
        return True, "Open"
    now = now_local()
    if now.weekday() > 4:
        return False, "The office is closed on Saturday and Sunday"
    t = now.strftime("%H:%M")
    if not (service["open_time"] <= t < service["close_time"]):
        return False, "The office is closed now (open %s to %s)" % (service["open_time"], service["close_time"])
    return True, "Open"


def queue_info(service_id):
    rows = db.query(
        "SELECT number, status FROM tickets WHERE service_id=? AND queue_date=? "
        "AND status IN ('waiting','in_service') ORDER BY number", (service_id, today()))
    serving = [r["number"] for r in rows if r["status"] == "in_service"]
    waiting = [r["number"] for r in rows if r["status"] == "waiting"]
    return {"now_serving": serving[0] if serving else None,
            "waiting_count": len(waiting), "waiting": waiting}


def service_to_dict(s):
    is_open, msg = office_status(s)
    q = queue_info(s["id"])
    return {
        "id": s["id"], "name": s["name"], "office": s["office"], "location": s["location"],
        "open_time": s["open_time"], "close_time": s["close_time"],
        "avg_minutes": s["avg_minutes"], "description": s["description"],
        "keywords": s["keywords"],
        "what_to_bring": [x for x in s["what_to_bring"].split("\n") if x.strip()],
        "is_open": is_open, "status_message": msg, "paused": bool(s["queue_paused"]),
        "now_serving": q["now_serving"], "waiting_count": q["waiting_count"],
    }


def ticket_to_dict(t):
    s = db.query("SELECT * FROM services WHERE id=?", (t["service_id"],), one=True)
    info = {"number": t["number"], "status": t["status"], "service_id": s["id"],
            "service_name": s["name"], "office": s["office"], "location": s["location"]}
    if t["status"] == "waiting":
        ahead = db.query(
            "SELECT COUNT(*) AS c FROM tickets WHERE service_id=? AND queue_date=? "
            "AND status='waiting' AND number<?", (t["service_id"], t["queue_date"], t["number"]),
            one=True)["c"]
        busy = db.query(
            "SELECT COUNT(*) AS c FROM tickets WHERE service_id=? AND queue_date=? "
            "AND status='in_service'", (t["service_id"], t["queue_date"]), one=True)["c"]
        info["people_ahead"] = ahead
        info["wait_minutes"] = (ahead + busy) * s["avg_minutes"]   # rough guess only
    return info


def error(message, code=400):
    return jsonify(error=message), code


TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def clean_service(data):
    """Check the data sent by the admin form. Returns (values, error_message)."""
    def text(key):
        return str(data.get(key, "")).strip()

    for key in ("name", "office", "location"):
        if not text(key):
            return None, "%s is required" % key.capitalize()
    if not TIME_RE.match(text("open_time")) or not TIME_RE.match(text("close_time")):
        return None, "Times must look like 09:00"
    if text("open_time") >= text("close_time"):
        return None, "Opening time must be before closing time"
    try:
        avg = int(data.get("avg_minutes"))
    except (TypeError, ValueError):
        return None, "Average minutes must be a number"
    if not 1 <= avg <= 120:
        return None, "Average minutes must be between 1 and 120"

    bring = data.get("what_to_bring", "")
    if isinstance(bring, list):
        bring = "\n".join(bring)
    bring = "\n".join(x.strip() for x in str(bring).split("\n") if x.strip())
    return {"name": text("name"), "office": text("office"), "location": text("location"),
            "open_time": text("open_time"), "close_time": text("close_time"),
            "avg_minutes": avg, "what_to_bring": bring,
            "description": text("description"), "keywords": text("keywords")}, None


# ---------------------------------------------------------------- login checks

def login_required(admin_only=False):
    """Decorator for API routes that only logged in staff/admin may use."""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return error("Please log in first", 401)
            if admin_only and session.get("role") != "admin":
                return error("Only the administrator can do this", 403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def can_manage(service_id):
    """Admin can manage every queue, staff only their own office."""
    return session.get("role") == "admin" or session.get("service_id") == service_id


def get_service_or_404(service_id):
    s = db.query("SELECT * FROM services WHERE id=?", (service_id,), one=True)
    if s is None:
        abort(404)
    return s


# ---------------------------------------------------------------- student sign in

# these pages can be opened without signing in as a student
OPEN_PATHS = ("/static/", "/signin", "/api/student-login", "/login", "/api/login",
              "/api/logout", "/health", "/qr/", "/staff", "/admin", "/api/staff/", "/api/admin/")


@app.before_request
def require_sign_in():
    if request.path.startswith(OPEN_PATHS):
        return None
    if session.get("student_email") or session.get("user_id"):
        return None
    if request.path.startswith("/api/"):
        return error("Please sign in with your university email", 401)
    return redirect("/signin?next=" + quote(request.path))


def safe_next(value):
    """Only allow going back to a page on our own website."""
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


@app.route("/signin")
def signin_page():
    next_url = safe_next(request.args.get("next"))
    if session.get("student_email"):
        return redirect(next_url)
    return render_template("signin.html", next_url=next_url, domain=ALLOWED_DOMAIN)


@app.route("/api/student-login", methods=["POST"])
def api_student_login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    if not EMAIL_RE.match(email):
        return error("Please use your university email, like BSEE26017@%s" % ALLOWED_DOMAIN)
    session["student_email"] = email
    log.info("student %s signed in", email)
    return jsonify(roll=email.split("@")[0].upper())


# ---------------------------------------------------------------- pages

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/guide")
def guide_page():
    return render_template("guide.html")


@app.route("/service/<int:service_id>")
def service_page(service_id):
    s = service_to_dict(get_service_or_404(service_id))
    return render_template("service.html", s=s)


@app.route("/ticket/<token>")
def ticket_page(token):
    return render_template("ticket.html", token=token)


@app.route("/login")
def login_page():
    return render_template("login.html")


@app.route("/staff")
def staff_page():
    if not session.get("user_id"):
        return redirect("/login")
    return render_template("staff.html")


@app.route("/admin")
def admin_page():
    if session.get("role") != "admin":
        return redirect("/login")
    return render_template("admin.html")


@app.route("/qr/<int:service_id>.png")
def qr_code(service_id):
    get_service_or_404(service_id)
    img = qrcode.make(request.host_url.rstrip("/") + "/service/%d" % service_id)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


@app.route("/health")
def health():
    return jsonify(status="ok")


# ---------------------------------------------------------------- student API

@app.route("/api/services")
def api_services():
    q = request.args.get("q", "").strip().lower()
    rows = db.query("SELECT * FROM services ORDER BY name")
    result = []
    for s in rows:
        text = " ".join([s["name"], s["office"], s["description"], s["keywords"]]).lower()
        if q and q not in text:
            continue
        result.append(service_to_dict(s))
    return jsonify(result)


@app.route("/api/services/<int:service_id>")
def api_service(service_id):
    return jsonify(service_to_dict(get_service_or_404(service_id)))


@app.route("/api/guide")
def api_guide():
    # swap the service slugs for real service ids
    def resolve(node):
        out = {"question": node.get("question"), "options": []}
        for opt in node["options"]:
            item = {"label": opt["label"]}
            if "next" in opt:
                item["next"] = resolve(opt["next"])
            else:
                row = db.query("SELECT id FROM services WHERE slug=?", (opt["service"],), one=True) \
                    if opt["service"] else None
                item["service_id"] = row["id"] if row else None
            out["options"].append(item)
        return out
    return jsonify(tree=resolve(GUIDE), contact=CONTACT)


@app.route("/api/services/<int:service_id>/join", methods=["POST"])
def api_join(service_id):
    s = get_service_or_404(service_id)
    email = session.get("student_email")
    if not email:
        return error("Please sign in with your university email first", 401)
    is_open, msg = office_status(s)
    if not is_open:
        return error(msg, 400)

    # a student can only have one active ticket in each line
    old = db.query("SELECT token FROM tickets WHERE service_id=? AND queue_date=? AND student_email=? "
                   "AND status IN ('waiting','in_service')", (service_id, today(), email), one=True)
    if old:
        return jsonify(error="You already have a ticket in this line", token=old["token"]), 409

    token = secrets.token_urlsafe(8)
    for _ in range(5):      # retry if two students join at the exact same moment
        last = db.query("SELECT MAX(number) AS m FROM tickets WHERE service_id=? AND queue_date=?",
                        (service_id, today()), one=True)["m"] or 0
        try:
            db.execute("INSERT INTO tickets (service_id, number, queue_date, token, student_email, status, created_at, updated_at)"
                       " VALUES (?,?,?,?,?, 'waiting', ?, ?)",
                       (service_id, last + 1, today(), token, email, now_text(), now_text()))
            break
        except sqlite3.IntegrityError:
            continue
    else:
        return error("Could not create a ticket, please try again", 500)

    log.info("ticket %d created for service %d", last + 1, service_id)
    return jsonify(token=token, number=last + 1), 201


@app.route("/api/tickets/<token>")
def api_ticket(token):
    t = db.query("SELECT * FROM tickets WHERE token=?", (token,), one=True)
    if t is None:
        return error("Ticket not found", 404)
    return jsonify(ticket_to_dict(t))


@app.route("/api/tickets/<token>/cancel", methods=["POST"])
def api_cancel(token):
    t = db.query("SELECT * FROM tickets WHERE token=?", (token,), one=True)
    if t is None:
        return error("Ticket not found", 404)
    if t["status"] != "waiting":
        return error("Only a waiting ticket can be cancelled")
    db.execute("UPDATE tickets SET status='cancelled', updated_at=? WHERE id=?", (now_text(), t["id"]))
    return jsonify(ok=True)


# ---------------------------------------------------------------- login API

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    user = db.query("SELECT * FROM users WHERE lower(username)=lower(?)", (str(data.get("username", "")).strip(),), one=True)
    if user is None or not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        log.warning("failed login for '%s'", data.get("username"))
        return error("Wrong username or password", 401)
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["service_id"] = user["service_id"]
    log.info("user %s logged in", user["username"])
    return jsonify(username=user["username"], role=user["role"])


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify(ok=True)


# ---------------------------------------------------------------- staff API

@app.route("/api/staff/services")
@login_required()
def api_staff_services():
    if session["role"] == "admin":
        rows = db.query("SELECT * FROM services ORDER BY name")
    else:
        rows = db.query("SELECT * FROM services WHERE id=?", (session["service_id"],))
    return jsonify([service_to_dict(s) for s in rows])


@app.route("/api/staff/services/<int:service_id>/queue")
@login_required()
def api_staff_queue(service_id):
    s = get_service_or_404(service_id)
    if not can_manage(service_id):
        return error("This is not your office", 403)
    rows = db.query(
        "SELECT id, number, status, student_email FROM tickets WHERE service_id=? AND queue_date=? "
        "AND status IN ('waiting','in_service') ORDER BY number", (service_id, today()))

    def item(r):
        return {"id": r["id"], "number": r["number"], "roll": r["student_email"].split("@")[0].upper()}
    current = next((item(r) for r in rows if r["status"] == "in_service"), None)
    waiting = [item(r) for r in rows if r["status"] == "waiting"]
    return jsonify(service=service_to_dict(s), current=current, waiting=waiting)


@app.route("/api/staff/services/<int:service_id>/call-next", methods=["POST"])
@login_required()
def api_call_next(service_id):
    get_service_or_404(service_id)
    if not can_manage(service_id):
        return error("This is not your office", 403)
    if db.query("SELECT id FROM tickets WHERE service_id=? AND queue_date=? AND status='in_service'",
                (service_id, today()), one=True):
        return error("Finish or miss the current ticket first")
    nxt = db.query("SELECT * FROM tickets WHERE service_id=? AND queue_date=? AND status='waiting' "
                   "ORDER BY number LIMIT 1", (service_id, today()), one=True)
    if nxt is None:
        return error("Nobody is waiting")
    db.execute("UPDATE tickets SET status='in_service', updated_at=? WHERE id=?", (now_text(), nxt["id"]))
    log.info("%s called ticket %d (service %d)", session["username"], nxt["number"], service_id)
    return jsonify(id=nxt["id"], number=nxt["number"])


def finish_ticket(ticket_id, new_status):
    t = db.query("SELECT * FROM tickets WHERE id=?", (ticket_id,), one=True)
    if t is None:
        return error("Ticket not found", 404)
    if not can_manage(t["service_id"]):
        return error("This is not your office", 403)
    if t["status"] != "in_service":
        return error("Only the ticket that is in service can be changed")
    db.execute("UPDATE tickets SET status=?, updated_at=? WHERE id=?", (new_status, now_text(), ticket_id))
    log.info("%s marked ticket %d as %s", session["username"], t["number"], new_status)
    return jsonify(ok=True)


@app.route("/api/staff/tickets/<int:ticket_id>/finish", methods=["POST"])
@login_required()
def api_finish(ticket_id):
    return finish_ticket(ticket_id, "done")


@app.route("/api/staff/tickets/<int:ticket_id>/missed", methods=["POST"])
@login_required()
def api_missed(ticket_id):
    return finish_ticket(ticket_id, "missed")


@app.route("/api/staff/services/<int:service_id>/pause", methods=["POST"])
@login_required()
def api_pause(service_id):
    get_service_or_404(service_id)
    if not can_manage(service_id):
        return error("This is not your office", 403)
    paused = 1 if (request.get_json(silent=True) or {}).get("paused") else 0
    db.execute("UPDATE services SET queue_paused=? WHERE id=?", (paused, service_id))
    return jsonify(paused=bool(paused))


# ---------------------------------------------------------------- admin API

@app.route("/api/admin/services", methods=["POST"])
@login_required(admin_only=True)
def api_admin_add_service():
    values, err = clean_service(request.get_json(silent=True) or {})
    if err:
        return error(err)
    new_id = db.execute(
        "INSERT INTO services (name, office, location, open_time, close_time, avg_minutes,"
        " what_to_bring, description, keywords) VALUES (?,?,?,?,?,?,?,?,?)",
        (values["name"], values["office"], values["location"], values["open_time"],
         values["close_time"], values["avg_minutes"], values["what_to_bring"],
         values["description"], values["keywords"]))
    return jsonify(id=new_id), 201


@app.route("/api/admin/services/<int:service_id>", methods=["PUT"])
@login_required(admin_only=True)
def api_admin_update_service(service_id):
    get_service_or_404(service_id)
    values, err = clean_service(request.get_json(silent=True) or {})
    if err:
        return error(err)
    db.execute(
        "UPDATE services SET name=?, office=?, location=?, open_time=?, close_time=?,"
        " avg_minutes=?, what_to_bring=?, description=?, keywords=? WHERE id=?",
        (values["name"], values["office"], values["location"], values["open_time"],
         values["close_time"], values["avg_minutes"], values["what_to_bring"],
         values["description"], values["keywords"], service_id))
    return jsonify(ok=True)


@app.route("/api/admin/staff")
@login_required(admin_only=True)
def api_admin_staff():
    rows = db.query("SELECT u.id, u.username, u.role, s.name AS service_name FROM users u "
                    "LEFT JOIN services s ON s.id = u.service_id ORDER BY u.id")
    return jsonify([dict(r) for r in rows])


@app.route("/api/admin/staff", methods=["POST"])
@login_required(admin_only=True)
def api_admin_add_staff():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not re.match(r"^[A-Za-z0-9_.]{3,30}$", username):
        return error("Username must be 3-30 letters, numbers, _ or .")
    if len(password) < 6:
        return error("Password must be at least 6 characters")
    try:
        service_id = int(data.get("service_id"))
    except (TypeError, ValueError):
        return error("Please choose an office")
    if db.query("SELECT id FROM services WHERE id=?", (service_id,), one=True) is None:
        return error("That office does not exist")
    try:
        new_id = db.execute("INSERT INTO users (username, password_hash, role, service_id) VALUES (?,?,?,?)",
                            (username, generate_password_hash(password), "staff", service_id))
    except sqlite3.IntegrityError:
        return error("That username is already taken", 409)
    return jsonify(id=new_id), 201


@app.route("/api/admin/staff/<int:user_id>", methods=["DELETE"])
@login_required(admin_only=True)
def api_admin_delete_staff(user_id):
    if user_id == session["user_id"]:
        return error("You cannot delete your own account")
    db.execute("DELETE FROM users WHERE id=?", (user_id,))
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(debug=True)
