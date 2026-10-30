import json
import re
import urllib.request
import xmlrpc.client
from datetime import datetime
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for

from models import QUESTIONS_PER_EXAM, Enrollment, Exam, db

BASE_DIR = Path(__file__).resolve().parent

USER_SERVICE_URL = "http://localhost:5001"
PRINTING_SERVICE_RPC = "http://localhost:5003/RPC2"
PRINTING_SERVICE_URL = "http://localhost:5003"

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{BASE_DIR / 'admin.db'}"
app.config["SECRET_KEY"] = "admin-service-dev-key"
db.init_app(app)

with app.app_context():
    db.create_all()


def fetch_student_ids():
    try:
        with urllib.request.urlopen(f"{USER_SERVICE_URL}/api/users?role=student", timeout=3) as resp:
            return {u["id"] for u in json.load(resp)}
    except (OSError, ValueError):
        return None


def get_exam_or_404(exam_id):
    return db.get_or_404(Exam, exam_id)


@app.route("/")
def index():
    return redirect(url_for("list_exams"))


@app.route("/exams")
def list_exams():
    exams = Exam.query.order_by(Exam.date).all()
    return render_template("list_exams.html", exams=exams)


# AD_1 - Schedule an exam
@app.route("/exams/new", methods=["GET", "POST"])
def schedule_exam():
    if request.method == "POST":
        course = request.form.get("course", "").strip()
        date_str = request.form.get("date", "")
        try:
            date = datetime.strptime(date_str, "%Y-%m-%dT%H:%M")
        except ValueError:
            date = None

        if not course or date is None:
            flash("Please provide a course and a valid date and time.", "error")
            return render_template("schedule_exam.html", form=request.form)

        exam = Exam(course=course, date=date)
        db.session.add(exam)
        db.session.commit()
        flash(f"Exam #{exam.id} ({exam.course}) scheduled.", "success")
        return redirect(url_for("exam_detail", exam_id=exam.id))
    return render_template("schedule_exam.html", form={})


@app.route("/exams/<int:exam_id>")
def exam_detail(exam_id):
    exam = get_exam_or_404(exam_id)
    return render_template("exam_detail.html", exam=exam,
                           questions=QUESTIONS_PER_EXAM,
                           printing_url=PRINTING_SERVICE_URL)


# AD_2 - Bulk enroll students to an exam
@app.route("/exams/<int:exam_id>/enroll", methods=["GET", "POST"])
def enroll_students(exam_id):
    exam = get_exam_or_404(exam_id)
    if request.method == "POST":
        if exam.is_printed:
            flash("Resolution sheets were already printed for this exam; enrollments are closed.", "error")
            return redirect(url_for("exam_detail", exam_id=exam.id))

        raw = request.form.get("student_ids", "")
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        invalid = [t for t in tokens if not t.isdigit()]
        if invalid or not tokens:
            msg = f"Invalid identifiers: {', '.join(invalid)}" if invalid else "No identifiers given."
            flash(msg, "error")
            return render_template("enroll.html", exam=exam, student_ids=raw)

        ids = list(dict.fromkeys(int(t) for t in tokens))

        known_students = fetch_student_ids()
        if known_students is None:
            flash("User Service unreachable: the identifiers could not be validated.", "warning")
        else:
            unknown = [i for i in ids if i not in known_students]
            if unknown:
                flash("These identifiers are not students in the User Service: "
                      + ", ".join(map(str, unknown)), "error")
                return render_template("enroll.html", exam=exam, student_ids=raw)

        already = {e.student_id for e in exam.enrollments}
        new_ids = [i for i in ids if i not in already]
        for student_id in new_ids:
            db.session.add(Enrollment(exam_id=exam.id, student_id=student_id))
        db.session.commit()

        skipped = len(ids) - len(new_ids)
        msg = f"{len(new_ids)} students enrolled."
        if skipped:
            msg += f" {skipped} were already enrolled."
        flash(msg, "success")
        return redirect(url_for("exam_detail", exam_id=exam.id))
    return render_template("enroll.html", exam=exam, student_ids="")


@app.route("/exams/<int:exam_id>/enrollments/<int:student_id>/delete", methods=["POST"])
def remove_enrollment(exam_id, student_id):
    exam = get_exam_or_404(exam_id)
    if exam.is_printed:
        flash("Resolution sheets were already printed for this exam; enrollments are closed.", "error")
    else:
        Enrollment.query.filter_by(exam_id=exam_id, student_id=student_id).delete()
        db.session.commit()
        flash(f"Student {student_id} removed from the exam.", "success")
    return redirect(url_for("exam_detail", exam_id=exam_id))


# AD_3 - Order the printing of the exam resolution sheets (XML-RPC call to the Printing Service)
@app.route("/exams/<int:exam_id>/print", methods=["POST"])
def order_printing(exam_id):
    exam = get_exam_or_404(exam_id)
    if exam.is_printed:
        flash("Resolution sheets were already printed for this exam.", "error")
        return redirect(url_for("exam_detail", exam_id=exam.id))

    n_students = len(exam.enrollments)
    if n_students == 0:
        flash("Enroll students before ordering the printing.", "error")
        return redirect(url_for("exam_detail", exam_id=exam.id))

    try:
        printing = xmlrpc.client.ServerProxy(PRINTING_SERVICE_RPC)
        result = printing.print_exam(exam.id, exam.course,
                                     exam.date.strftime("%Y-%m-%d %H:%M"), n_students)
    except (OSError, xmlrpc.client.Error) as exc:
        flash(f"Could not reach the Printing Service: {exc}", "error")
        return redirect(url_for("exam_detail", exam_id=exam.id))

    exam.print_job_id = result["job_id"]
    exam.printed_sheets = result["sheets"]
    exam.printed_at = datetime.now()
    db.session.commit()
    flash(f"Printing ordered: {result['sheets']} resolution sheets "
          f"({result['pages']} pages), print job #{result['job_id']}.", "success")
    return redirect(url_for("exam_detail", exam_id=exam.id))


# ST_1 - List information about student enrollment in exams
@app.route("/enrollments")
def list_enrollments():
    student_id = request.args.get("student_id", type=int)
    query = Enrollment.query.join(Exam)
    if student_id is not None:
        query = query.filter(Enrollment.student_id == student_id)
    enrollments = query.order_by(Enrollment.student_id, Exam.date).all()
    return render_template("enrollments.html", enrollments=enrollments, student_id=student_id)


if __name__ == "__main__":
    app.run(port=5002, debug=True)
