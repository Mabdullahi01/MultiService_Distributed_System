# National Exams Correction System

A distributed system for managing the anonymous correction of paper-based national exams. Students answer on QR-coded resolution sheets with no name on them. The scanned sheets are split into individual answer pages, each professor grades a single question for every student, and the link between a student and their sheet is kept away from the services professors use.

The system is built from independent Flask microservices, each with its own SQLite database. They talk to each other over XML-RPC and JSON/HTTP.

> Developed for the *Internet-Based Applications Development* (ADInt) course at Instituto Superior Técnico, Lisbon. **Status:** Part 1 (core services) is complete. Part 2 (authentication proxy, grades and exam-presence services) is in progress.

## Architecture

```mermaid
flowchart LR
    SU([Super user]) --> US
    AD([Administrator]) --> AS
    AD --> CS
    PR([Professor]) --> CS
    ST([Student]) --> AS
    ST --> CS

    AS[Admin Service<br/>:5002] -- XML-RPC<br/>print_exam --> PS[Printing Service<br/>:5003]
    AS -. JSON: validate students .-> US[User Service<br/>:5001]
    CS[Correction Service<br/>:5004] -. JSON: validate professors .-> US

    US --- udb[(users.db)]
    AS --- adb[(admin.db)]
    PS --- pdb[(printing.db)]
    CS --- cdb[(correction.db)]
```

| Service | Responsibility |
|---|---|
| **User Service** | User registry (administrators, professors, students, invigilators): listing, single add, bulk CSV import, JSON API. Passwords are stored as salted hashes. |
| **Admin Service** | Scheduling exams, bulk-enrolling students, and ordering resolution sheets from the Printing Service over XML-RPC. |
| **Printing Service** | XML-RPC server that generates one PDF containing a resolution sheet per student. Each sheet carries a unique ID encoded in QR codes on every page. |
| **Correction Service** | Receives scanned PDFs, splits them into answer pages, reads and then removes the QR codes, assigns questions to professors, and records grades and comments. |

## How anonymity is preserved

Each service only sees part of the picture:

- The **Printing Service** receives only the *number* of students. It knows sheet IDs, but not who will use them.
- The **Correction Service** knows sheet IDs and grades, but not students. Professors see answer pages with the QR codes removed and never see the sheet ID.
- The **Admin Service** knows enrollments, but not which sheet each student got.
- The sheet-to-student link is recorded by the invigilator during the exam and will live in a separate Exam Presence Service (Part 2).

## Technical highlights

- **Scan processing pipeline.** OpenCV and PyMuPDF split uploaded scans into pages, group them into sheets by QR value, and work out the question number from the page's position in the sheet. Detection falls back from full-page decoding at two zoom levels to per-corner decoding, so it also works on rotated, noisy, JPEG-compressed scans.
- **QR removal.** QR codes are removed with PDF *redactions*, which delete the underlying pixels instead of drawing over them. Each page is then scanned again to confirm no readable code is left.
- **Validation.** A scan is rejected as a whole if its page count is wrong, if a sheet has no QR code or mixed QR codes, or if a sheet was already uploaded. Bulk user imports are all-or-nothing.
- **Unique sheet IDs.** The QR value is the database primary key, so it is unique across all exams. [`verify_qr_codes.py`](printing_service/verify_qr_codes.py) reads the generated PDFs back and checks that every page is readable and no value is repeated.
- **Loose coupling.** A service that calls another (for example, to validate an ID against the User Service) still works when the other is offline, with a warning instead of a failure.

## Tech stack

Python · Flask · Flask-SQLAlchemy · SQLite · XML-RPC (Flask-XML-RPC-Re) · PyMuPDF · OpenCV · qrcode · Jinja2 · HTML/CSS

## Getting started

Requires Python 3.10 or later.

```bash
git clone <https://github.com/Mabdullahi01/MultiService_Distributed_System.git>
cd MultiService_Distributed_System
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Start each service in its own terminal. The SQLite databases are created automatically on first run.

```bash
cd user_service       && ../venv/bin/python app.py   # http://localhost:5001
cd admin_service      && ../venv/bin/python app.py   # http://localhost:5002
cd printing_service   && ../venv/bin/python app.py   # http://localhost:5003
cd correction_service && ../venv/bin/python app.py   # http://localhost:5004
```

### Example walkthrough

1. **User Service:** bulk-add a few students and professors.
2. **Admin Service:** schedule an exam, enroll the students, then click **Order printing**.
3. **Printing Service:** open the generated PDF. Each 5-page sheet (cover + 4 questions) has its own QR code.
4. **Correction Service:** upload that PDF (or a scan of the printed sheets), assign a professor to each question, grade the answers, and view the totals under **Resolutions**.

## Project structure

```
├── user_service/         Users: list, add, bulk import, JSON API
├── admin_service/        Exams, enrollments, printing orders (XML-RPC client)
├── printing_service/     Sheet PDF generation (XML-RPC server), QR verification tool
├── correction_service/   Scan processing, professor assignments, grading
└── requirements.txt
```

Each service has the same layout: `app.py` (routes), `models.py` (SQLAlchemy models), `templates/` and `static/`.

## Roadmap (Part 2)

- [ ] Proxy web application with authentication and role-based menus
- [ ] Exam Presence Service: mobile-friendly page where invigilators scan a sheet's QR code and assign it to a student
- [ ] Grades Service: per-question grades and exam totals
- [ ] Students see their own final grade and corrected scans
- [ ] Per-user filtering of all listings
