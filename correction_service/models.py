from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

MAX_GRADE_PER_QUESTION = 5.0


class ProfessorAssignment(db.Model):
    __tablename__ = "professor_assignments"
    __table_args__ = (db.UniqueConstraint("exam_id", "question_number"),)

    id = db.Column(db.Integer, primary_key=True)
    professor_id = db.Column(db.Integer, nullable=False)
    exam_id = db.Column(db.Integer, nullable=False)
    question_number = db.Column(db.Integer, nullable=False)


class ExamCorrectionPdf(db.Model):
    __tablename__ = "exam_correction_pdfs"

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    pdf_file = db.Column(db.LargeBinary, nullable=False)
    n_pages = db.Column(db.Integer, nullable=False)
    n_sheets = db.Column(db.Integer, nullable=False)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    questions = db.relationship("QuestionCorrection", back_populates="exam_pdf",
                                order_by="QuestionCorrection.id")


class QuestionCorrection(db.Model):
    __tablename__ = "question_corrections"
    __table_args__ = (db.UniqueConstraint("sheet_id", "question_number"),)

    id = db.Column(db.Integer, primary_key=True)
    exam_pdf_id = db.Column(db.Integer, db.ForeignKey("exam_correction_pdfs.id"), nullable=False)
    exam_id = db.Column(db.Integer, nullable=False)
    sheet_id = db.Column(db.Integer, nullable=False)
    question_number = db.Column(db.Integer, nullable=False)
    page_pdf = db.Column(db.LargeBinary, nullable=False)
    page_png = db.Column(db.LargeBinary, nullable=False)
    evaluated = db.Column(db.Boolean, nullable=False, default=False)
    grade = db.Column(db.Float)
    comment = db.Column(db.Text)
    corrected_by = db.Column(db.Integer)
    corrected_at = db.Column(db.DateTime)

    exam_pdf = db.relationship("ExamCorrectionPdf", back_populates="questions")
