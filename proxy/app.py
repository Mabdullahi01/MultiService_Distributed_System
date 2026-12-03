"""Proxy: the single entry point for administrators, professors, students and invigilators.

It logs users in (asking the User Service whether the id and password are correct), checks
what the user's role may open, forwards the request to the right backend service and returns
that service's page to the browser.
"""
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from functools import wraps
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import (Flask, Response, abort, flash, redirect, render_template, request, session,
                   url_for)
from markupsafe import escape

BASE_DIR = Path(__file__).resolve().parent

SERVICE_API_KEY = os.environ.get("SERVICE_API_KEY", "adint-dev-api-key")
USER_SERVICE_URL = "http://localhost:5001"

# Services reachable through the Proxy: /<name>/<path> is forwarded to <url>/<path>.
SERVICES = {
    "admin": "http://localhost:5002",
    "printing": "http://localhost:5003",
    "correction": "http://localhost:5004",
}

# Which pages each role may open, as regular expressions over the path inside the service.
# Static files (CSS) of an allowed service are always allowed.
ACCESS = {
    "administrator": {
        "admin": [r".*"],
        "printing": [r".*"],
        "correction": [r".*"],
    },
    "professor": {
        "correction": [r"", r"to-correct", r"correct/\d+", r"corrected", r"pages/\d+/image"],
    },
    "student": {
        "admin": [r"enrollments"],
    },
    "invigilator": {},
}

# Menu shown on the home page and in the header, per role: (label, link).
MENUS = {
    "administrator": [
        ("Exams", "/admin/exams"),
        ("Schedule exam", "/admin/exams/new"),
        ("Enrollments", "/admin/enrollments"),
        ("Printed exams", "/printing/"),
        ("Assign professors", "/correction/assignments"),
        ("Upload scans", "/correction/upload"),
        ("Resolutions", "/correction/resolutions"),
    ],
    "professor": [
        ("To correct", "/correction/to-correct"),
        ("Corrected", "/correction/corrected"),
    ],
    "student": [
        ("My exams", "/admin/enrollments"),
    ],
    "invigilator": [],
}

# Response headers copied from the backend to the browser.
PASS_HEADERS = ("Content-Type", "Content-Disposition", "Cache-Control", "Last-Modified", "ETag")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("PROXY_SECRET_KEY", "proxy-dev-key")
app.config["SESSION_COOKIE_NAME"] = "proxy_session"
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024


def setup_logging():
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(log_dir / "proxy.log", maxBytes=1_000_000, backupCount=3)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


setup_logging()


def current_user():
    return session.get("user")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("login", next=request.full_path))
        return view(*args, **kwargs)
    return wrapper


def is_allowed(role, service, path):
    patterns = ACCESS.get(role, {}).get(service)
    if patterns is None:
        return False
    if path.startswith("static/"):
        return True
    return any(re.fullmatch(p, path.rstrip("/")) for p in patterns)


@app.context_processor
def inject_user():
    user = current_user()
    return {"user": user, "menu": MENUS.get(user["role"], []) if user else []}


@app.after_request
def log_request(response):
    if request.endpoint != "static":
        user = current_user()
        who = f"{user['id']}:{user['role']}" if user else "-"
        app.logger.info("%s %s -> %s (user=%s)", request.method,
                        request.full_path.rstrip("?"), response.status_code, who)
    return response


def check_credentials(user_id, password):
    """Ask the User Service. Returns (user dict, error message)."""
    body = json.dumps({"user_id": user_id, "password": password}).encode()
    req = urllib.request.Request(f"{USER_SERVICE_URL}/api/auth", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "X-API-Key": SERVICE_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.load(resp), None
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401):
            return None, "Wrong user id or password."
        app.logger.error("User Service answered %s to /api/auth", exc.code)
        return None, "The login service returned an error. Try again later."
    except (OSError, ValueError) as exc:
        app.logger.error("User Service unreachable: %s", exc)
        return None, "The login service is unreachable. Try again later."


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()
        user, error = check_credentials(user_id, request.form.get("password", ""))
        if error:
            app.logger.warning("login FAILED for user_id=%s from %s", user_id, request.remote_addr)
            flash(error, "error")
            return render_template("login.html", user_id=user_id)
        session.clear()
        session["user"] = {"id": user["id"], "name": user["name"], "role": user["role"]}
        app.logger.info("login: user_id=%s role=%s", user["id"], user["role"])
        next_url = request.args.get("next", "")
        return redirect(next_url if next_url.startswith("/") and not next_url.startswith("//")
                        else url_for("home"))
    if current_user():
        return redirect(url_for("home"))
    return render_template("login.html", user_id="")


@app.route("/logout", methods=["POST"])
def logout():
    user = current_user()
    if user:
        app.logger.info("logout: user_id=%s", user["id"])
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def home():
    return render_template("home.html")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let redirects from the backends reach the browser instead of following them here."""

    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def user_bar_html(user):
    return (
        '<div style="background:#1d2433;color:#fff;font:14px -apple-system,Segoe UI,sans-serif;'
        'padding:8px 20px;display:flex;gap:16px;align-items:center">'
        '<a href="/" style="color:#fff;font-weight:600;text-decoration:none">&larr; National Exams</a>'
        f'<span style="margin-left:auto;opacity:.8">{escape(user["name"])} &middot; {escape(user["role"])}</span>'
        '<form method="post" action="/logout" style="margin:0">'
        '<button style="background:none;border:1px solid #fff6;color:#fff;border-radius:6px;'
        'padding:3px 10px;cursor:pointer">Log out</button></form></div>'
    )


@app.route("/<service>/", defaults={"path": ""}, methods=["GET", "POST"])
@app.route("/<service>/<path:path>", methods=["GET", "POST"])
@login_required
def forward(service, path):
    if service not in SERVICES:
        abort(404)
    user = current_user()
    if not is_allowed(user["role"], service, path):
        app.logger.warning("DENIED user_id=%s role=%s %s /%s/%s",
                           user["id"], user["role"], request.method, service, path)
        abort(403)

    args = request.args.to_dict(flat=False)
    # ST_1: a student only ever sees their own enrollments.
    if user["role"] == "student" and service == "admin" and path.rstrip("/") == "enrollments":
        args = {"student_id": [str(user["id"])]}

    base = SERVICES[service]
    url = f"{base}/{path}"
    if args:
        url += "?" + urllib.parse.urlencode(args, doseq=True)

    headers = {
        "X-API-Key": SERVICE_API_KEY,
        "X-User-Id": str(user["id"]),
        "X-User-Role": user["role"],
        "X-Forwarded-Prefix": f"/{service}",
    }
    if request.content_type:
        headers["Content-Type"] = request.content_type
    # Only pass the backend's own session cookie (used for its flash messages).
    cookie_name = f"{service}_session"
    if cookie_name in request.cookies:
        headers["Cookie"] = f"{cookie_name}={request.cookies[cookie_name]}"

    body = request.get_data() if request.method == "POST" else None
    req = urllib.request.Request(url, data=body, headers=headers, method=request.method)
    try:
        resp = _opener.open(req, timeout=120)
    except urllib.error.HTTPError as exc:  # 3xx (not followed), 4xx and 5xx
        resp = exc
    except OSError as exc:
        app.logger.error("service %s unreachable: %s", service, exc)
        return render_template("service_down.html", service=service), 502

    content = resp.read()
    out = Response(content, status=resp.getcode())
    for name in PASS_HEADERS:
        if resp.headers.get(name):
            out.headers[name] = resp.headers[name]
    location = resp.headers.get("Location")
    if location:
        if location.startswith(base):
            location = f"/{service}" + location[len(base):]
        out.headers["Location"] = location
    for cookie in resp.headers.get_all("Set-Cookie") or []:
        out.headers.add("Set-Cookie", cookie)

    if out.mimetype == "text/html":
        html = content.decode("utf-8", errors="replace")
        html = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + user_bar_html(user), html, count=1)
        out.set_data(html.encode("utf-8"))
    return out


@app.errorhandler(403)
def forbidden(_):
    return render_template("error.html", code=403,
                           message="Your role does not have access to this page."), 403


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", code=404, message="Page not found."), 404


if __name__ == "__main__":
    # For the exam-presence page on phones, run with ssl_context="adhoc" (camera needs HTTPS).
    app.run(host=os.environ.get("PROXY_HOST", "127.0.0.1"), port=8000, debug=True)
