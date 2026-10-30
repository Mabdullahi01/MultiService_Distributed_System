import json
import urllib.request
from datetime import datetime
from itertools import groupby
from pathlib import Path

from flask import Flask, Response, flash, redirect, render_template, request, url_for

from models import (MAX_GRADE_PER_QUESTION, ExamCorrectionPdf, ProfessorAssignment,
                    QuestionCorrection, db)
from pdf_processing import PAGES_PER_SHEET, QUESTIONS_PER_EXAM, ScanError, process_scan

BASE_DIR = Path(__file__).resolve().parent

USER_SERVICE_URL = "http://localhost:5001"

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{BASE_DIR / 'correction.db'}"
app.config["SECRET_KEY"] = "correction-service-dev-key"
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
db.init_app(app)

with app.app_context():
    db.create_all()


def fetch_professor_ids():
    try:
        with urllib.request.urlopen(f"{USER_SERVICE_URL}/api/users?role=professor", timeout=3) as resp:
            return {u["id"] for u in json.load(resp)}
    except (OSError, ValueError):
        return None


def assignment_map():
    return {(a.exam_id, a.question_number): a.professor_id for a in ProfessorAssignment.query}


@app.context_processor
def inject_constants():
    return {"questions": QUESTIONS_PER_EXAM, "max_grade": MAX_GRADE_PER_QUESTION}


@app.route("/")
def index():
    stats = {
        "uploads": ExamCorrectionPdf.query.count(),
        "pages": QuestionCorrection.query.count(),
        "pending": QuestionCorrection.query.filter_by(evaluated=False).count(),
        "corrected": QuestionCorrection.query.filter_by(evaluated=True).count(),
        "assignments": ProfessorAssignment.query.count(),
    }
    return render_template("index.html", stats=stats)


# AD_4 - Assign professors to the correction of specific exam questions
@app.route("/assignments", methods=["GET", "POST"])
def assignments():
    if request.method == "POST":
        exam_id = request.form.get("exam_id", type=int)
        question = request.form.get("question_number", type=int)
        professor_id = request.form.get("professor_id", type=int)
        if not exam_id or not professor_id or question not in range(1, QUESTIONS_PER_EXAM + 1):
            flash("Please provide an exam, a question (1-4) and a professor identifier.", "error")
            return redirect(url_for("assignments"))

        professors = fetch_professor_ids()
        if professors is None:
            flash("User Service unreachable: the professor identifier was not validated.", "warning")
        elif professor_id not in professors:
            flash(f"User {professor_id} is not a professor in the User Service.", "error")
            return redirect(url_for("assignments"))

        assignment = ProfessorAssignment.query.filter_by(exam_id=exam_id, question_number=question).first()
        if assignment:
            assignment.professor_id = professor_id
            flash(f"Exam {exam_id}, question {question} reassigned to professor {professor_id}.", "success")
        else:
            db.session.add(ProfessorAssignment(exam_id=exam_id, question_number=question,
                                               professor_id=professor_id))
            flash(f"Professor {professor_id} assigned to exam {exam_id}, question {question}.", "success")
        db.session.commit()
        return redirect(url_for("assignments"))

    rows = ProfessorAssignment.query.order_by(ProfessorAssignment.exam_id,
                                              ProfessorAssignment.question_number).all()
    return render_template("assignments.html", assignments=rows)


@app.route("/assignments/<int:assignment_id>/delete", methods=["POST"])
def delete_assignment(assignment_id):
    assignment = db.get_or_404(ProfessorAssignment, assignment_id)
    db.session.delete(assignment)
    db.session.commit()
    flash("Assignment removed.", "success")
    return redirect(url_for("assignments"))


# AD_5 - Upload the scan of the exam resolutions
@app.route("/upload", methods=["GET", "POST"])
def upload_scan():
    if request.method == "POST":
        exam_id = request.form.get("exam_id", type=int)
        uploaded = request.files.get("scan")
        if not exam_id or not uploaded or not uploaded.filename:
            flash("Please provide the exam identifier and a PDF file.", "error")
            return redirect(url_for("upload_scan"))

        pdf_bytes = uploaded.read()
        try:
            pages, warnings = process_scan(pdf_bytes)
        except ScanError as exc:
            flash(f"Upload rejected: {exc}.", "error")
            return redirect(url_for("upload_scan"))

        sheet_ids = sorted({p["sheet_id"] for p in pages})
        already = sorted({q.sheet_id for q in
                          QuestionCorrection.query.filter(QuestionCorrection.sheet_id.in_(sheet_ids))})
        if already:
            flash("Upload rejected: these sheets were already uploaded: "
                  + ", ".join(map(str, already)) + ".", "error")
            return redirect(url_for("upload_scan"))

        scan = ExamCorrectionPdf(exam_id=exam_id, filename=uploaded.filename, pdf_file=pdf_bytes,
                                 n_pages=len(sheet_ids) * PAGES_PER_SHEET, n_sheets=len(sheet_ids))
        db.session.add(scan)
        for p in pages:
            db.session.add(QuestionCorrection(exam_pdf=scan, exam_id=exam_id, **p))
        db.session.commit()

        for warning in warnings:
            flash(f"Warning: {warning}.", "warning")
        flash(f"Scan uploaded: {scan.n_sheets} sheets split into {len(pages)} question pages "
              f"ready for correction.", "success")
        return redirect(url_for("upload_scan"))

    scans = ExamCorrectionPdf.query.order_by(ExamCorrectionPdf.uploaded_at.desc()).all()
    return render_template("upload.html", scans=scans, pages_per_sheet=PAGES_PER_SHEET)


@app.route("/uploads/<int:scan_id>/pdf")
def scan_pdf(scan_id):
    scan = db.get_or_404(ExamCorrectionPdf, scan_id)
    return Response(scan.pdf_file, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{scan.filename}"'})


@app.route("/pages/<int:page_id>/image")
def page_image(page_id):
    page = db.get_or_404(QuestionCorrection, page_id)
    return Response(page.page_png, mimetype="image/png")


def filtered_pages(evaluated):
    query = QuestionCorrection.query.filter_by(evaluated=evaluated)
    exam_id = request.args.get("exam_id", type=int)
    question = request.args.get("question", type=int)
    professor_id = request.args.get("professor_id", type=int)
    if exam_id:
        query = query.filter_by(exam_id=exam_id)
    if question:
        query = query.filter_by(question_number=question)
    if professor_id:
        mine = ProfessorAssignment.query.filter_by(professor_id=professor_id).all()
        query = query.filter(db.or_(*[
            db.and_(QuestionCorrection.exam_id == a.exam_id,
                    QuestionCorrection.question_number == a.question_number) for a in mine
        ])) if mine else query.filter(db.false())
    pages = query.order_by(QuestionCorrection.exam_id, QuestionCorrection.question_number,
                           QuestionCorrection.id).all()
    return pages, {"exam_id": exam_id, "question": question, "professor_id": professor_id}


# PR_1 - List assigned resolutions that should be corrected
@app.route("/to-correct")
def to_correct():
    pages, filters = filtered_pages(evaluated=False)
    return render_template("to_correct.html", pages=pages, filters=filters, assigned=assignment_map())


# PR_2 - Correct an answer
@app.route("/correct/<int:page_id>", methods=["GET", "POST"])
def correct(page_id):
    page = db.get_or_404(QuestionCorrection, page_id)
    assigned = assignment_map().get((page.exam_id, page.question_number))

    if request.method == "POST":
        grade = request.form.get("grade", type=float)
        if grade is None or not 0 <= grade <= MAX_GRADE_PER_QUESTION:
            flash(f"The grade must be a number between 0 and {MAX_GRADE_PER_QUESTION:g}.", "error")
            return redirect(url_for("correct", page_id=page.id))
        page.grade = grade
        page.comment = request.form.get("comment", "").strip() or None
        page.evaluated = True
        page.corrected_by = assigned
        page.corrected_at = datetime.now()
        db.session.commit()
        flash(f"Answer #{page.id} graded {grade:g}/{MAX_GRADE_PER_QUESTION:g}.", "success")

        next_page = (QuestionCorrection.query
                     .filter_by(exam_id=page.exam_id, question_number=page.question_number, evaluated=False)
                     .order_by(QuestionCorrection.id).first())
        if next_page and request.form.get("action") == "next":
            return redirect(url_for("correct", page_id=next_page.id))
        return redirect(url_for("to_correct", exam_id=page.exam_id, question=page.question_number))

    remaining = QuestionCorrection.query.filter_by(exam_id=page.exam_id, question_number=page.question_number,
                                                   evaluated=False).count()
    return render_template("correct.html", page=page, assigned=assigned, remaining=remaining)


# PR_3 - List corrected answers
@app.route("/corrected")
def corrected():
    pages, filters = filtered_pages(evaluated=True)
    return render_template("corrected.html", pages=pages, filters=filters)


# ST_3 - See exam resolution scans and corrections (partial: no student identification yet)
@app.route("/resolutions")
def resolutions():
    exam_id = request.args.get("exam_id", type=int)
    query = QuestionCorrection.query
    if exam_id:
        query = query.filter_by(exam_id=exam_id)
    pages = query.order_by(QuestionCorrection.exam_id, QuestionCorrection.sheet_id,
                           QuestionCorrection.question_number).all()
    sheets = []
    for (exam, sheet_id), group in groupby(pages, key=lambda p: (p.exam_id, p.sheet_id)):
        group = list(group)
        graded = all(p.evaluated for p in group)
        sheets.append({
            "exam_id": exam,
            "sheet_id": sheet_id,
            "pages": group,
            "complete": graded,
            "total": sum(p.grade for p in group) if graded else None,
        })
    return render_template("resolutions.html", sheets=sheets, exam_id=exam_id)


if __name__ == "__main__":
    app.run(port=5004, debug=True)
