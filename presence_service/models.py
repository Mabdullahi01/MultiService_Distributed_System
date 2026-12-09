from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Attendance(db.Model):
    """EI_1: a student was present at an exam and received this resolution sheet.

    This is the only place in the system that links a student to a sheet (the sheets
    themselves carry only a QR code), so it is what later lets a grade reach the student.
    """
    __tablename__ = "student_exam_attendance"
    __table_args__ = (db.UniqueConstraint("exam_id", "student_id"),)

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, nullable=False)
    exam_id = db.Column(db.Integer, nullable=False)
    # What the QR code holds. Kept as text so it can become a UUID later.
    sheet_id = db.Column(db.String(64), nullable=False, unique=True)
    invigilator_id = db.Column(db.Integer)
    registered_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    def to_dict(self):
        return {
            "student_id": self.student_id,
            "exam_id": self.exam_id,
            "sheet_id": self.sheet_id,
            "invigilator_id": self.invigilator_id,
            "registered_at": self.registered_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
