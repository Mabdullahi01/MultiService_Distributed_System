from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class PrintJob(db.Model):
    __tablename__ = "print_jobs"

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, nullable=False, unique=True)
    course = db.Column(db.String(120), nullable=False)
    exam_date = db.Column(db.String(32), nullable=False)
    n_sheets = db.Column(db.Integer, nullable=False)
    n_pages = db.Column(db.Integer, nullable=False)
    pdf_file = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    sheets = db.relationship("ResolutionSheet", back_populates="print_job",
                             order_by="ResolutionSheet.id")


class ResolutionSheet(db.Model):
    __tablename__ = "resolution_sheets"

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, nullable=False)
    print_job_id = db.Column(db.Integer, db.ForeignKey("print_jobs.id"), nullable=False)
    sheet_number = db.Column(db.Integer, nullable=False)

    print_job = db.relationship("PrintJob", back_populates="sheets")
