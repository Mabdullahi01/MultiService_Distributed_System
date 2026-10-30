from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

QUESTIONS_PER_EXAM = 4


class Exam(db.Model):
    __tablename__ = "exams"

    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.DateTime, nullable=False)
    course = db.Column(db.String(120), nullable=False)

    print_job_id = db.Column(db.Integer)
    printed_sheets = db.Column(db.Integer)
    printed_at = db.Column(db.DateTime)

    enrollments = db.relationship("Enrollment", back_populates="exam",
                                  cascade="all, delete-orphan",
                                  order_by="Enrollment.student_id")

    @property
    def is_printed(self):
        return self.print_job_id is not None


class Enrollment(db.Model):
    __tablename__ = "enrollments"
    __table_args__ = (db.UniqueConstraint("exam_id", "student_id"),)

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey("exams.id"), nullable=False)
    student_id = db.Column(db.Integer, nullable=False)

    exam = db.relationship("Exam", back_populates="enrollments")
