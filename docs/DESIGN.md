# CampusGuide - System Design

## 1. Overview

```
 Student / Staff / Admin (browser)
        |   HTML pages + JavaScript (fetch)
        v
 Flask app (app.py)  --- REST API (JSON) --->  login, queue rules, validation
        |
        v
 SQLite database (db.py): services, users, tickets
```

The pages are plain HTML. JavaScript calls the REST API to load data and to do actions (join, call next...).
Every rule (office open?, who is allowed?, which ticket is next?) is checked again on the server,
because the browser cannot be trusted.

## 2. Database

```
services (1) ----< tickets (many)
services (1) ----< users  (staff belong to one service; admin has none)
```

| Table | Main columns |
| --- | --- |
| services | id, name, office, location, open_time, close_time, avg_minutes, what_to_bring, description, keywords, queue_paused |
| users | id, username, password_hash, role (`staff`/`admin`), service_id |
| tickets | id, service_id, number, queue_date, token, student_email, status, created_at, updated_at |

- A ticket status is one of: `waiting`, `in_service`, `done`, `missed`, `cancelled`.
- `UNIQUE (service_id, queue_date, number)` stops two students getting the same number.
  The line restarts from 1 every day.
- `token` is a random code in the ticket link, so students can check only their own ticket.
- Tickets store the student's university email only so that one student cannot take many tickets in one line and staff can see the roll number. Public pages and the ticket page never show it.

## 3. Ticket life cycle

```
 join -> waiting --call next--> in_service --finish--> done
            |                        |
         cancel                      +--missed--> missed
            v
        cancelled
```

Waiting time (a rough guess) = (people ahead + 1 if someone is being served) x average minutes of that service.

## 4. API list

| Method and path | Who | What it does |
| --- | --- | --- |
| POST `/api/student-login` | everyone | sign in with a university email (`BSEE26017@itu.edu.pk`) |
| GET `/api/services?q=` | signed-in student | list / search services |
| GET `/api/services/<id>` | signed-in student | one service with line status |
| GET `/api/guide` | signed-in student | question guide + help desk contact |
| POST `/api/services/<id>/join` | signed-in student | take a ticket (only if office is open and queue not paused) |
| GET `/api/tickets/<token>` | ticket owner | status, people ahead, waiting time |
| POST `/api/tickets/<token>/cancel` | ticket owner | cancel a waiting ticket |
| POST `/api/login`, `/api/logout` | staff/admin | start / end session |
| GET `/api/staff/services` | staff/admin | offices the user may manage |
| GET `/api/staff/services/<id>/queue` | staff/admin | who is being served and who is waiting |
| POST `/api/staff/services/<id>/call-next` | staff/admin | call the next waiting ticket |
| POST `/api/staff/tickets/<id>/finish` | staff/admin | finish the current visit |
| POST `/api/staff/tickets/<id>/missed` | staff/admin | mark the current ticket as missed |
| POST `/api/staff/services/<id>/pause` | staff/admin | pause / resume the queue |
| POST `/api/admin/services`, PUT `/api/admin/services/<id>` | admin | add / edit a service |
| GET, POST `/api/admin/staff`, DELETE `/api/admin/staff/<id>` | admin | manage staff accounts |

Other routes: `/signin` `/` `/guide` `/service/<id>` `/ticket/<token>` `/login` `/staff` `/admin`,
`/qr/<id>.png` (QR code of the service page), `/health` (used by the hosting site).

## 5. Security and quality choices

| Requirement from the proposal | How it is done |
| --- | --- |
| Only staff can manage the queue | `login_required` on all staff routes (401 if not logged in) |
| Staff only manage their own office | `can_manage()` check (403 for another office) |
| Only admin changes offices / accounts | `login_required(admin_only=True)` (403 for staff) |
| Passwords | stored as hashes (Werkzeug), never as plain text |
| Only university students use the site | email must match `<letters><digits>@itu.edu.pk` before any page opens (format check only, no verification code) |
| Public screens show numbers only | ticket pages show numbers; roll numbers are visible to staff only |
| Sessions | HttpOnly cookie, SameSite=Lax, Secure on the live server (OWASP session guidance) |
| SQL injection | all queries use `?` placeholders |
| XSS | Jinja auto-escapes; JavaScript uses `esc()` before writing HTML |
| Reliable | tickets are saved in the database, so a page refresh does not lose the place |
| Accessible | labels on inputs, keyboard focus outline, "skip to content" link, works on phones |

## 6. Test plan

`pytest` runs 50 automatic tests (queue order, closed office, demo mode, paused queue, duplicate tickets,
cancel, wrong password, hashed passwords, 401/403 permission checks, admin validation, pages load).

Manual checks for the demo and the five-student trial:

0. Open the website: it must send you to the sign-in page; `abc@gmail.com` must be rejected, `BSEE26017@itu.edu.pk` must work.
1. Find "transcript" with the search box and with the question guide.
2. Join the line on a phone through the QR code; refresh the ticket page - the place is kept.
3. Log in as `staff1`, press *Call next*, then *Finish visit*; the student page changes to "Finished".
4. Try `/admin` as staff - it must send you to the login page.
5. Log in as `admin`, change an office time, check the service page shows the new time.

## 7. Project plan (from the proposal)

| Weeks | Work |
| --- | --- |
| 1-2 | Collect common service questions |
| 3-5 | Service list, office information, question guide |
| 6-8 | Ticket creation and queue status |
| 9-10 | Phone layout, waiting times |
| 11-12 | Student trial, fix problems |
| 13-14 | User guide, final report, demo |
