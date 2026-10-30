import csv
import io
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

from models import ROLES, User, db

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{BASE_DIR / 'users.db'}"
app.config["SECRET_KEY"] = "user-service-dev-key"
db.init_app(app)

with app.app_context():
    db.create_all()


def create_user(name, password, role):
    name = (name or "").strip()
    password = password or ""
    role = (role or "").strip().lower()
    if not name:
        return None, "name is required"
    if not password:
        return None, "password is required"
    if role not in ROLES:
        return None, f"invalid role '{role}' (expected one of: {', '.join(ROLES)})"
    user = User(name=name, role=role)
    user.set_password(password)
    db.session.add(user)
    return user, None


@app.route("/")
def index():
    return redirect(url_for("list_users"))


# SU_1 - List system users
@app.route("/users")
def list_users():
    role = request.args.get("role")
    query = User.query
    if role in ROLES:
        query = query.filter_by(role=role)
    users = query.order_by(User.id).all()
    counts = {r: User.query.filter_by(role=r).count() for r in ROLES}
    return render_template("list_users.html", users=users, roles=ROLES,
                           current_role=role, counts=counts)


# SU_2 - Add user to the system
@app.route("/users/add", methods=["GET", "POST"])
def add_user():
    if request.method == "POST":
        user, error = create_user(request.form.get("name"),
                                  request.form.get("password"),
                                  request.form.get("role"))
        if error:
            flash(error.capitalize() + ".", "error")
            return render_template("add_user.html", roles=ROLES, form=request.form)
        db.session.commit()
        flash(f"User '{user.name}' created with id {user.id}.", "success")
        return redirect(url_for("list_users"))
    return render_template("add_user.html", roles=ROLES, form={})


# SU_3 - Bulk add users (CSV file upload or pasted text: name,password,role)
@app.route("/users/bulk", methods=["GET", "POST"])
def bulk_add_users():
    if request.method == "POST":
        uploaded = request.files.get("csv_file")
        if uploaded and uploaded.filename:
            text = uploaded.read().decode("utf-8-sig")
        else:
            text = request.form.get("csv_text", "")

        created, errors = [], []
        for line_no, row in enumerate(csv.reader(io.StringIO(text)), start=1):
            if not row or all(not cell.strip() for cell in row):
                continue
            if line_no == 1 and row[0].strip().lower() == "name":
                continue
            if len(row) != 3:
                errors.append(f"Line {line_no}: expected 3 columns, got {len(row)}")
                continue
            user, error = create_user(*row)
            if error:
                errors.append(f"Line {line_no}: {error}")
            else:
                created.append(user)

        if errors:
            db.session.rollback()
            flash("No users were added. Fix the following lines and try again:", "error")
            return render_template("bulk_add.html", errors=errors, csv_text=text)

        db.session.commit()
        if created:
            flash(f"{len(created)} users added (ids {created[0].id}-{created[-1].id}).", "success")
        else:
            flash("The input did not contain any users.", "error")
        return redirect(url_for("list_users"))
    return render_template("bulk_add.html", errors=[], csv_text="")


@app.route("/api/users")
def api_list_users():
    query = User.query
    role = request.args.get("role")
    if role:
        query = query.filter_by(role=role)
    return jsonify([u.to_dict() for u in query.order_by(User.id)])


@app.route("/api/users/<int:user_id>")
def api_get_user(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({"error": "user not found"}), 404
    return jsonify(user.to_dict())


if __name__ == "__main__":
    app.run(port=5001, debug=True)
