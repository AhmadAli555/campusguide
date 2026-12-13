# CampusGuide

CampusGuide is a website that helps university students find the right office, see what to bring,
and join a queue online (with a ticket number and an estimated waiting time). Staff call students
in order, and an administrator manages the offices and staff accounts.

Made for the **Applications of ICT** lab semester project by Ahmad Ali (BSEE26017) and
Armaghan Ul Haq (BSEE26107). Instructor: Sir Abdul Wahab.

- **Live website:** https://campusguide123.pythonanywhere.com
- **GitHub:** https://github.com/AhmadAli555/campusguide

> All office information is made-up sample data. The website does not use any real student records.

### Student sign-in (important)

Students open the website by typing their university email, for example `BSEE26017@itu.edu.pk`.
The server checks that the email has the right shape (letters + digits) and the right university
domain (`@itu.edu.pk`). The domain can be changed with the `ALLOWED_EMAIL_DOMAIN` setting.

This is a simple access gate, not a full identity check: we do **not** send a verification code,
so the website cannot prove that the person really owns that email. A possible future improvement is
emailing a one-time code. The email is saved only so that one student cannot take many tickets in the
same line, and so staff can see the roll number of the student they call. Public pages show ticket
numbers only.

## What it can do

| For | Features |
| --- | --- |
| Students | Sign in with university email (like BSEE26017@itu.edu.pk), search services, answer a short question guide, see office hours / location / what to bring, join a queue (web page or QR code), check ticket status and waiting time, cancel the ticket |
| Staff | Log in, call the next ticket, finish a visit, mark a student as missed, pause / resume the queue |
| Administrator | Add or edit services (hours, location, checklist), add or delete staff accounts |

## Technologies

| Part | What we used |
| --- | --- |
| Frontend | HTML, CSS, JavaScript (no framework) |
| Backend | Python 3 + Flask (REST API returning JSON) |
| Database | SQLite (3 tables: `services`, `users`, `tickets`) |
| Login | Sessions, passwords saved as hashes, roles `staff` and `admin` |
| Testing | pytest (50 tests) |
| Hosting | PythonAnywhere (free) |

## Run it on your own computer

```bash
git clone <your-github-link>
cd campusguide
python -m venv .venv
source .venv/bin/activate        # on Windows:  .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000

The database file `campusguide.db` is created automatically with sample data the first time.

**Demo mode:** offices are only open on weekdays during their hours, so joining the queue is blocked
at night or on weekends. For the class demo, turn the hours check off:

```bash
DEMO_MODE=1 python app.py        # Windows (PowerShell):  $env:DEMO_MODE="1"; python app.py
```

### Sample accounts

| Username | Password | Role |
| --- | --- | --- |
| `admin` | `admin123` | Administrator |
| `staff1` | `staff123` | Staff - Transcript (Examination Office) |
| `staff2` | `staff123` | Staff - Fee Voucher (Accounts Office) |
| `staff3` | `staff123` | Staff - Student ID Card (Registrar Office) |
| `staff4` | `staff123` | Staff - Student Portal Help (IT Services Office) |

On the live website, set your own passwords with the `ADMIN_PASSWORD` and `STAFF_PASSWORD`
environment variables. They are applied every time the website starts, so they also work if an old
database file is reused.

## Run the tests

```bash
pytest
```

The tests use a temporary database, so they never touch the real data. They check the queue order,
closed offices, paused queues, cancelling, login, staff/admin permissions and the form checks.

## Deploy on PythonAnywhere (free, no card)

1. Make a free **Beginner** account at pythonanywhere.com.
2. Open **Consoles > Bash** and run:
   ```bash
   git clone https://github.com/<your-username>/campusguide.git
   cd campusguide
   mkvirtualenv myenv --python=python3.10
   pip install flask "qrcode[pil]" tzdata
   ```
3. **Web** tab > **Add a new web app** > **Manual configuration** > **Python 3.10**.
4. Set *Source code* to `/home/<username>/campusguide` and *Virtualenv* to `/home/<username>/.virtualenvs/myenv`.
5. Open the **WSGI configuration file**, delete everything and paste:
   ```python
   import sys, os
   path = '/home/<username>/campusguide'
   if path not in sys.path:
       sys.path.insert(0, path)
   os.environ['SECRET_KEY'] = 'a-long-random-text'
   os.environ['ADMIN_PASSWORD'] = 'your-admin-password'
   os.environ['STAFF_PASSWORD'] = 'your-staff-password'
   os.environ['DEMO_MODE'] = '1'
   from app import app as application
   ```
6. Press the green **Reload** button and open `https://<username>.pythonanywhere.com`.

To update the live site after changing the code on GitHub:

```bash
cd ~/campusguide
rm -f campusguide.db
git checkout -- .
git pull
```

then press **Reload** on the Web tab. (Render.com also works with `gunicorn app:app`, but it may ask
for a card for verification.)

## Folder guide

```
app.py            routes, API, login and permission checks
db.py             database tables, sample data, small query helpers
templates/        HTML pages (student pages, login, staff page, admin page)
static/           style.css and common.js
tests/            pytest tests
docs/DESIGN.md    system design (diagram, tables, API list, security)
```

## Things we did not do (and why)

No mobile app, SMS, appointment booking or student records, because the proposal limits the first
version to a small project that can be finished in one semester. This is also not an AI project, so
there are no models, embeddings or RAG parts.
