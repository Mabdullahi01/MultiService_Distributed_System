"""Exam Presence Service (EI_1).

Invigilators use one mobile page (reached through the Proxy) to pick an exam, enter a
student, scan the QR code of the resolution sheet the student received and register it.
The page talks to this service only through the REST endpoints below (AJAX).

Other services also read from it: GET /api/sheets/<sheet_id> tells which student
wrote a sheet (for grades), and GET /api/exams/<id>/attendance gives the attendance list.
"""
import hmac
import json
import logging
import os
import urllib.error
import urllib.request
import xmlrpc.client
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from sqlalchemy.exc import IntegrityError
from werkzeug.middleware.proxy_fix import ProxyFix

from models import Attendance, db

BASE_DIR = Path(__file__).resolve().parent

SERVICE_API_KEY = os.environ.get("SERVICE_API_KEY", "adint-dev-api-key")
USER_SERVICE_URL = "http://localhost:5001"
ADMIN_SERVICE_URL = "http://localhost:5002"
PRINTING_SERVICE_RPC = "http://localhost:5003/RPC2"

# Roles (as sent by the Proxy in X-User-Role) that may register or remove presences.
WRITE_ROLES = {"invigilator", "administrator"}

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{BASE_DIR / 'presence.db'}"
app.config["SECRET_KEY"] = os.environ.get("PRESENCE_SECRET_KEY", "presence-service-dev-key")
app.config["SESSION_COOKIE_NAME"] = "presence_session"
# Behind the Proxy: X-Forwarded-Prefix (/presence) gives the page the right base URL.
app.wsgi_app = ProxyFix(app.wsgi_app, x_prefix=1)
db.init_app(app)


def setup_logging():
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(log_dir / "presence_service.log", maxBytes=1_000_000, backupCount=3)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


setup_logging()

with app.app_context():
    db.create_all()


class ServiceError(Exception):
    """Another service could not be reached, so the data could not be validated."""


def admin_get(path):
    """GET JSON from the Admin Service. Returns None on 404."""
    req = urllib.request.Request(f"{ADMIN_SERVICE_URL}{path}", headers={"X-API-Key": SERVICE_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise ServiceError(f"the Admin Service answered {exc.code}") from exc
    except (OSError, ValueError) as exc:
        raise ServiceError("the Admin Service is unreachable") from exc


def printed_sheets(exam_id):
    """Ids (as text) of the sheets printed for an exam (legacy XML-RPC Printing Service)."""
    try:
        sheets = xmlrpc.client.ServerProxy(PRINTING_SERVICE_RPC).get_exam_sheets(exam_id)
    except (OSError, xmlrpc.client.Error) as exc:
        raise ServiceError("the Printing Service is unreachable") from exc
    return {str(s) for s in sheets}


def student_names():
    """{student id: name}; empty if the User Service is down (names are only a help)."""
    req = urllib.request.Request(f"{USER_SERVICE_URL}/api/users?role=student",
                                 headers={"X-API-Key": SERVICE_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return {u["id"]: u["name"] for u in json.load(resp)}
    except (OSError, ValueError):
        return {}


def error(message, status):
    return jsonify({"error": message}), status


def current_user_id():
    value = request.headers.get("X-User-Id", "")
    return int(value) if value.isdigit() else None


@app.before_request
def check_api_key():
    # Only the Proxy and the other services know the key: browsers never reach this
    # service directly.
    if request.endpoint == "static":
        return None
    if not hmac.compare_digest(request.headers.get("X-API-Key", ""), SERVICE_API_KEY):
        app.logger.warning("rejected %s %s from %s (bad or missing API key)",
                           request.method, request.path, request.remote_addr)
        return error("invalid or missing API key", 401)
    if request.method in ("POST", "DELETE") and request.headers.get("X-User-Role") not in WRITE_ROLES:
        return error("only invigilators can register presences", 403)
    return None


@app.after_request
def log_request(response):
    if request.endpoint != "static":
        app.logger.info("%s %s -> %s (user=%s:%s)", request.method, request.full_path.rstrip("?"),
                        response.status_code, request.headers.get("X-User-Id", "-"),
                        request.headers.get("X-User-Role", "-"))
    return response


# The single page of the service (the "mobile application").
@app.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------------
# REST API
# ---------------------------------------------------------------------------

@app.route("/api/exams")
def api_exams():
    """Exams from the Admin Service, with how many students are registered in each."""
    try:
        exams = admin_get("/api/exams")
    except ServiceError as exc:
        return error(f"Cannot load the exams: {exc}.", 503)
    counts = dict(db.session.query(Attendance.exam_id, db.func.count(Attendance.id))
                  .group_by(Attendance.exam_id).all())
    for exam in exams:
        exam["registered"] = counts.get(exam["id"], 0)
    return jsonify(exams)


@app.route("/api/exams/<int:exam_id>/attendance")
def api_attendance(exam_id):
    """Every enrolled student of the exam and the sheet they received (if any)."""
    try:
        exam = admin_get(f"/api/exams/{exam_id}")
    except ServiceError as exc:
        return error(f"Cannot load the exam: {exc}.", 503)
    if exam is None:
        return error(f"Exam {exam_id} does not exist.", 404)

    registered = {a.student_id: a for a in Attendance.query.filter_by(exam_id=exam_id)}
    names = student_names()
    students = []
    for student_id in exam.pop("students"):
        a = registered.get(student_id)
        students.append({
            "student_id": student_id,
            "name": names.get(student_id),
            "sheet_id": a.sheet_id if a else None,
            "registered_at": a.registered_at.strftime("%H:%M") if a else None,
        })
    return jsonify({"exam": exam, "students": students,
                    "registered": len(registered), "total": len(students)})


@app.route("/api/exams/<int:exam_id>/attendance", methods=["POST"])
def api_register(exam_id):
    """EI_1: register that a student is present and received a sheet.

    Body: {"student_id": 12, "sheet_id": "57"}
    """
    data = request.get_json(silent=True) or {}
    student = str(data.get("student_id", "")).strip()
    sheet_id = str(data.get("sheet_id", "")).strip()
    if not student.isdigit():
        return error("Enter the student's identifier (a number).", 400)
    if not sheet_id:
        return error("Scan or type the sheet's QR code.", 400)
    student_id = int(student)

    # Data from other services: the exam, its enrolled students and its printed sheets.
    try:
        exam = admin_get(f"/api/exams/{exam_id}")
        if exam is None:
            return error(f"Exam {exam_id} does not exist.", 404)
        if student_id not in exam["students"]:
            return error(f"Student {student_id} is not enrolled in this exam.", 422)
        if not exam["printed"]:
            return error("The resolution sheets of this exam were not printed yet.", 422)
        if sheet_id not in printed_sheets(exam_id):
            return error(f"Sheet {sheet_id} was not printed for this exam.", 422)
    except ServiceError as exc:
        return error(f"Cannot validate the data: {exc}. Try again.", 503)

    # Repeated information: one sheet per student, and each sheet used only once.
    used = Attendance.query.filter_by(sheet_id=sheet_id).first()
    if used:
        return error(f"Sheet {sheet_id} was already given to student {used.student_id}.", 409)
    mine = Attendance.query.filter_by(exam_id=exam_id, student_id=student_id).first()
    if mine:
        return error(f"Student {student_id} already has sheet {mine.sheet_id}. "
                     "Undo that registration first to give them another sheet.", 409)

    attendance = Attendance(exam_id=exam_id, student_id=student_id, sheet_id=sheet_id,
                            invigilator_id=current_user_id())
    db.session.add(attendance)
    try:
        db.session.commit()
    except IntegrityError:  # two invigilators registering the same thing at the same time
        db.session.rollback()
        return error("This student or sheet was just registered by someone else.", 409)
    app.logger.info("presence: exam=%s student=%s sheet=%s invigilator=%s",
                    exam_id, student_id, sheet_id, attendance.invigilator_id)
    return jsonify(attendance.to_dict()), 201


@app.route("/api/exams/<int:exam_id>/attendance/<int:student_id>", methods=["DELETE"])
def api_unregister(exam_id, student_id):
    """Undo a registration (e.g. the wrong sheet was scanned)."""
    attendance = Attendance.query.filter_by(exam_id=exam_id, student_id=student_id).first()
    if attendance is None:
        return error(f"Student {student_id} is not registered in this exam.", 404)
    db.session.delete(attendance)
    db.session.commit()
    app.logger.info("presence removed: exam=%s student=%s sheet=%s by=%s",
                    exam_id, student_id, attendance.sheet_id, current_user_id())
    return "", 204


@app.route("/api/sheets/<sheet_id>")
def api_sheet(sheet_id):
    """Which student wrote a sheet (for the Grades Service). Not reachable through the Proxy."""
    attendance = Attendance.query.filter_by(sheet_id=sheet_id).first()
    if attendance is None:
        return error(f"Sheet {sheet_id} is not assigned to any student.", 404)
    return jsonify(attendance.to_dict())


@app.route("/api/students/<int:student_id>/sheets")
def api_student_sheets(student_id):
    """The sheets a student received, one per exam (for ST_3)."""
    rows = Attendance.query.filter_by(student_id=student_id).order_by(Attendance.exam_id)
    return jsonify([a.to_dict() for a in rows])


if __name__ == "__main__":
    app.run(port=5006, debug=True)
