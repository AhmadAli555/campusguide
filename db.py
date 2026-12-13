# db.py - everything that talks to the SQLite database lives here
import os
import sqlite3
from werkzeug.security import generate_password_hash

# the database file (can be changed with an environment variable)
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "campusguide.db"))


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row          # lets us use row["name"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def query(sql, args=(), one=False):
    """Run a SELECT and return the rows (or just one row)."""
    conn = get_db()
    rows = conn.execute(sql, args).fetchall()
    conn.close()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    """Run an INSERT / UPDATE / DELETE and return the new row id."""
    conn = get_db()
    try:
        cur = conn.execute(sql, args)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    slug         TEXT UNIQUE,
    name         TEXT NOT NULL,
    office       TEXT NOT NULL,
    location     TEXT NOT NULL,
    open_time    TEXT NOT NULL,          -- like 09:00
    close_time   TEXT NOT NULL,          -- like 15:00
    avg_minutes  INTEGER NOT NULL DEFAULT 5,
    what_to_bring TEXT NOT NULL DEFAULT '',   -- one item per line
    description  TEXT NOT NULL DEFAULT '',
    keywords     TEXT NOT NULL DEFAULT '',
    queue_paused INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('staff', 'admin')),
    service_id    INTEGER REFERENCES services(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id  INTEGER NOT NULL REFERENCES services(id) ON DELETE CASCADE,
    number      INTEGER NOT NULL,
    queue_date  TEXT NOT NULL,           -- the line restarts from 1 every day
    token       TEXT NOT NULL UNIQUE,    -- secret code the student uses to check the ticket
    student_email TEXT NOT NULL DEFAULT '',  -- who took the ticket (only staff can see it)
    status      TEXT NOT NULL DEFAULT 'waiting'
                CHECK (status IN ('waiting', 'in_service', 'done', 'missed', 'cancelled')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (service_id, queue_date, number)
);
"""

# made-up sample data for the three services (we do not have real office data)
SAMPLE_SERVICES = [
    ("transcript", "Transcript", "Examination Office", "Admin Block, Ground Floor, Room G-12",
     "09:00", "15:00", 8,
     "CNIC copy\nStudent ID card\nPaid transcript fee voucher\nFilled transcript request form",
     "Get an official transcript of your marks and grades.",
     "transcript marks grades result degree official"),
    ("fees", "Fee Voucher and Fee Problems", "Accounts Office", "Admin Block, First Floor, Room F-04",
     "09:00", "16:00", 5,
     "Student ID card or roll number\nYour last paid fee voucher\nCNIC copy",
     "Ask for a new fee voucher or fix a mistake in your fee.",
     "fee voucher challan payment dues bank money"),
    ("idcard", "Student ID Card", "Registrar Office", "Admin Block, Ground Floor, Room G-05",
     "10:00", "14:00", 6,
     "Two passport size photos\nAdmission letter\nCNIC or B-form copy\nApplication letter (if the card was lost)",
     "Get a new student card or replace a lost one.",
     "id card student card lost new replace photo"),
    ("portal", "Student Portal Help", "IT Services Office", "Admin Block, First Floor, Room F-10",
     "09:00", "16:00", 5,
     "Student ID card\nCNIC copy\nYour university email address\nYour phone (to show the problem on the screen)",
     "Get help with student portal login, password reset, wrong information or course registration.",
     "student portal login password reset account course registration email"),
]


def init_db():
    """Create the tables and sample data. Also safe to run on an older database."""
    conn = get_db()
    conn.executescript(SCHEMA)

    # older databases do not have the student_email column yet, so add it
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(tickets)")]
    if "student_email" not in columns:
        conn.execute("ALTER TABLE tickets ADD COLUMN student_email TEXT NOT NULL DEFAULT ''")

    # add any sample service that is missing (slug is unique, so nothing is added twice)
    conn.executemany(
        "INSERT OR IGNORE INTO services (slug, name, office, location, open_time, close_time,"
        " avg_minutes, what_to_bring, description, keywords) VALUES (?,?,?,?,?,?,?,?,?,?)",
        SAMPLE_SERVICES)

    admin_pw = os.environ.get("ADMIN_PASSWORD", "admin123")
    staff_pw = os.environ.get("STAFF_PASSWORD", "staff123")
    conn.execute("INSERT OR IGNORE INTO users (username, password_hash, role) VALUES (?,?,?)",
                 ("admin", generate_password_hash(admin_pw), "admin"))
    sample_names = ["admin"]
    for i, svc in enumerate(SAMPLE_SERVICES, start=1):   # one staff account per sample service
        row = conn.execute("SELECT id FROM services WHERE slug=?", (svc[0],)).fetchone()
        conn.execute("INSERT OR IGNORE INTO users (username, password_hash, role, service_id) VALUES (?,?,?,?)",
                     ("staff%d" % i, generate_password_hash(staff_pw), "staff", row["id"]))
        sample_names.append("staff%d" % i)

    # If ADMIN_PASSWORD / STAFF_PASSWORD are set, the sample accounts always use them.
    # (This fixes the "my password does not work" problem when an old database file is reused.)
    if os.environ.get("ADMIN_PASSWORD"):
        conn.execute("UPDATE users SET password_hash=? WHERE username='admin'",
                     (generate_password_hash(admin_pw),))
    if os.environ.get("STAFF_PASSWORD"):
        for name in sample_names[1:]:
            conn.execute("UPDATE users SET password_hash=? WHERE username=?",
                         (generate_password_hash(staff_pw), name))
    conn.commit()
    conn.close()
