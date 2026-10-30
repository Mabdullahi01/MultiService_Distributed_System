from pathlib import Path
from xmlrpc.client import Fault

from flask import Flask, Response, render_template
from flask_xmlrpcre.xmlrpcre import XMLRPCHandler

from models import PrintJob, ResolutionSheet, db
from sheet_generator import QUESTIONS_PER_EXAM, generate_sheets_pdf, pages_per_sheet

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{BASE_DIR / 'printing.db'}"
app.config["SECRET_KEY"] = "printing-service-dev-key"
db.init_app(app)

with app.app_context():
    db.create_all()

handler = XMLRPCHandler("api")
handler.connect(app, "/RPC2")


@handler.register
def print_exam(exam_id, course, exam_date, n_students):
    if n_students <= 0:
        raise Fault(1, "n_students must be a positive number")
    if PrintJob.query.filter_by(exam_id=exam_id).first():
        raise Fault(2, f"resolution sheets for exam {exam_id} were already printed")

    sheet_pages = pages_per_sheet()
    job = PrintJob(exam_id=exam_id, course=course, exam_date=exam_date,
                   n_sheets=n_students, n_pages=n_students * sheet_pages, pdf_file=b"")
    db.session.add(job)
    sheets = [ResolutionSheet(exam_id=exam_id, print_job=job, sheet_number=n)
              for n in range(1, n_students + 1)]
    db.session.add_all(sheets)
    db.session.flush()

    job.pdf_file = generate_sheets_pdf([s.id for s in sheets], f"{course} - {exam_date}")
    db.session.commit()

    return {
        "job_id": job.id,
        "sheets": job.n_sheets,
        "pages": job.n_pages,
        "first_sheet_id": sheets[0].id,
        "last_sheet_id": sheets[-1].id,
    }


@handler.register
def get_exam_sheets(exam_id):
    return [s.id for s in ResolutionSheet.query.filter_by(exam_id=exam_id).order_by(ResolutionSheet.id)]


@app.route("/")
def list_jobs():
    jobs = PrintJob.query.order_by(PrintJob.created_at.desc()).all()
    return render_template("list_jobs.html", jobs=jobs)


@app.route("/jobs/<int:job_id>")
def job_detail(job_id):
    job = db.get_or_404(PrintJob, job_id)
    return render_template("job_detail.html", job=job, questions=QUESTIONS_PER_EXAM)


@app.route("/jobs/<int:job_id>/pdf")
def job_pdf(job_id):
    job = db.get_or_404(PrintJob, job_id)
    filename = f"exam_{job.exam_id}_resolution_sheets.pdf"
    return Response(job.pdf_file, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})


if __name__ == "__main__":
    app.run(port=5003, debug=True)
