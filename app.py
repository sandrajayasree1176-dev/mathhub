"""
MathHub – Multi-User Client-Server Subtraction and Calculation History System.

Backend built with Python Flask, SQLite, Werkzeug password hashing,
session-based authentication, and CSRF protection.
"""

from __future__ import annotations

import csv
import hmac
import io
import math
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from typing import Any

from flask import (
    Flask,
    Response,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "mathhub_multiuser.db"
DATABASE_PATH = Path(os.environ.get("DATABASE_PATH") or DEFAULT_DB_PATH)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_NUMBER_INPUT_LENGTH = 64
MAX_NAME_LENGTH = 100
MAX_EMAIL_LENGTH = 254
MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128

IS_PRODUCTION = (
    os.environ.get("FLASK_ENV") == "production"
    or os.environ.get("RENDER") == "true"
    or os.environ.get("SESSION_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
)

app = Flask(__name__)
if IS_PRODUCTION or os.environ.get("TRUST_PROXY") == "1":
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    DATABASE=str(DATABASE_PATH),
)


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection with foreign keys enabled."""
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"], timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception: BaseException | None = None) -> None:
    """Close the SQLite connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """Create the users and calculations tables if they do not exist."""
    db_path = Path(app.config["DATABASE"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path, timeout=10.0) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS calculations (
                calculation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                num1 REAL NOT NULL,
                num2 REAL NOT NULL,
                result REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_calculations_user_id
            ON calculations (user_id, calculation_id DESC)
            """
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Security, CSRF, and Authentication Helpers
# ---------------------------------------------------------------------------


def get_csrf_token() -> str:
    """Return the current session CSRF token, generating one if needed."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def is_valid_csrf() -> bool:
    """Validate CSRF token from request header or form body."""
    session_token = session.get("csrf_token")
    if not session_token:
        return False

    submitted_token = (
        request.headers.get("X-CSRFToken")
        or request.headers.get("X-CSRF-Token")
        or request.form.get("csrf_token")
        or ""
    )
    if not submitted_token:
        return False
    return hmac.compare_digest(session_token, submitted_token)


def wants_json_response() -> bool:
    """Return True when the request targets a JSON API endpoint."""
    return (
        request.path in {"/subtract", "/history"}
        or request.path.startswith("/history/")
        or request.is_json
    )


@app.before_request
def protect_against_csrf() -> Response | tuple[Response, int] | None:
    """Enforce CSRF token validation on all state-changing HTTP requests."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if not is_valid_csrf():
            if wants_json_response():
                return (
                    jsonify(
                        {
                            "error": "Invalid or missing CSRF token. Please refresh the page and try again."
                        }
                    ),
                    403,
                )
            flash(
                "Your session token expired or was invalid. Please try again.",
                "error",
            )
            if request.endpoint == "register":
                return redirect(url_for("register"))
            return redirect(url_for("login"))
    return None


@app.after_request
def add_security_headers(response: Response) -> Response:
    """Attach basic browser security headers to every response."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.context_processor
def inject_template_globals() -> dict[str, Any]:
    """Expose CSRF token and current year to all Jinja2 templates."""
    return {
        "csrf_token": get_csrf_token,
        "current_year": datetime.now(timezone.utc).year,
    }


def get_current_user() -> sqlite3.Row | None:
    """Return the authenticated user row from SQLite, or None if logged out."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    db = get_db()
    user = db.execute(
        "SELECT user_id, name, email, created_at FROM users WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.clear()
        return None
    return user


def login_required_page(view):
    """Protect HTML routes; redirect unauthenticated users to the login page."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please log in to access your MathHub dashboard.", "warning")
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)

    return wrapped


def login_required_api(view):
    """Protect JSON API routes; return 401 JSON if unauthenticated."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            return (
                jsonify({"error": "Authentication required. Please log in again."}),
                401,
            )
        g.user = user
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# Validation & Formatting Helpers
# ---------------------------------------------------------------------------


def utc_now_str() -> str:
    """Return current UTC timestamp formatted for SQLite storage and display."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_finite_number(raw_value: Any, label: str) -> Decimal:
    """Parse a JSON value into a finite Decimal that fits safely in float64."""
    if raw_value is None or isinstance(raw_value, bool):
        raise ValueError(f"{label} must be a valid number.")

    if isinstance(raw_value, (int, float)):
        if isinstance(raw_value, float) and not math.isfinite(raw_value):
            raise ValueError(f"{label} cannot be NaN or infinite.")
        text = str(raw_value)
    elif isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            raise ValueError(f"{label} is required.")
        if len(text) > MAX_NUMBER_INPUT_LENGTH:
            raise ValueError(
                f"{label} is too long (maximum {MAX_NUMBER_INPUT_LENGTH} characters)."
            )
        if text.lower() in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
            raise ValueError(f"{label} cannot be NaN or infinite.")
        if "_" in text:
            raise ValueError(f"{label} must be a valid number.")
    else:
        raise ValueError(f"{label} must be a valid number.")

    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"{label} must be a valid decimal or integer number.") from exc

    if not dec.is_finite():
        raise ValueError(f"{label} cannot be NaN or infinite.")

    try:
        as_float = float(dec)
    except OverflowError as exc:
        raise ValueError(f"{label} is outside the supported numeric range.") from exc

    if not math.isfinite(as_float):
        raise ValueError(f"{label} is outside the supported numeric range.")

    # Normalize negative zero to zero
    if dec == 0:
        return Decimal("0")
    return dec


def format_number(value: float) -> str:
    """Format a float cleanly for display without trailing '.0' or '-0'."""
    if value == 0:
        return "0"
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    text = repr(float(value))
    if "e" in text or "E" in text:
        return text
    return text


def serialize_calculation(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite calculation row to a JSON-serializable dictionary."""
    num1 = 0.0 if row["num1"] == 0 else float(row["num1"])
    num2 = 0.0 if row["num2"] == 0 else float(row["num2"])
    result = 0.0 if row["result"] == 0 else float(row["result"])
    return {
        "calculation_id": row["calculation_id"],
        "user_id": row["user_id"],
        "num1": num1,
        "num2": num2,
        "result": result,
        "num1_display": format_number(num1),
        "num2_display": format_number(num2),
        "result_display": format_number(result),
        "created_at": row["created_at"],
    }


def fetch_user_calculations(user_id: int, search_query: str = "") -> list[dict[str, Any]]:
    """Fetch only the specified user's calculations, optionally filtered by query."""
    db = get_db()
    rows = db.execute(
        """
        SELECT calculation_id, user_id, num1, num2, result, created_at
        FROM calculations
        WHERE user_id = ?
        ORDER BY calculation_id DESC
        """,
        (user_id,),
    ).fetchall()

    items = [serialize_calculation(row) for row in rows]
    cleaned_query = search_query.strip().lower()
    if not cleaned_query:
        return items

    matched = []
    for item in items:
        haystack = " ".join(
            [
                str(item["calculation_id"]),
                f"#{item['calculation_id']}",
                item["num1_display"],
                item["num2_display"],
                item["result_display"],
                f"{item['num1_display']} - {item['num2_display']} = {item['result_display']}",
                item["created_at"],
            ]
        ).lower()
        if cleaned_query in haystack:
            matched.append(item)
    return matched


def count_user_calculations(user_id: int) -> int:
    """Return total calculation count belonging to the specified user."""
    db = get_db()
    row = db.execute(
        "SELECT COUNT(*) AS total FROM calculations WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return int(row["total"]) if row else 0


# ---------------------------------------------------------------------------
# Page Routes (Authentication & Dashboard)
# ---------------------------------------------------------------------------


@app.route("/health", methods=["GET"])
def health():
    """Lightweight health check endpoint for cloud platforms like Render."""
    return jsonify({"status": "ok"}), 200


@app.route("/", methods=["GET"])
def index():
    """Redirect authenticated users to the dashboard and guests to login."""
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    """Handle student registration with validation and secure password hashing."""
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    form_data = {"name": "", "email": ""}

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {"name": name, "email": email}
        errors: list[str] = []

        if not name:
            errors.append("Student name is required.")
        elif len(name) < 2 or len(name) > MAX_NAME_LENGTH:
            errors.append(
                f"Student name must be between 2 and {MAX_NAME_LENGTH} characters."
            )

        if not email:
            errors.append("Email address is required.")
        elif len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < MIN_PASSWORD_LENGTH:
            errors.append(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
            )
        elif len(password) > MAX_PASSWORD_LENGTH:
            errors.append(
                f"Password must be no longer than {MAX_PASSWORD_LENGTH} characters."
            )

        if not confirm_password:
            errors.append("Please confirm your password.")
        elif password and password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            db = get_db()
            existing = db.execute(
                "SELECT user_id FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if existing is not None:
                errors.append(
                    "An account with this email address is already registered."
                )
            else:
                try:
                    password_hash = generate_password_hash(password)
                    db.execute(
                        """
                        INSERT INTO users (name, email, password_hash, created_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (name, email, password_hash, utc_now_str()),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    errors.append(
                        "An account with this email address is already registered."
                    )
                else:
                    flash(
                        "Registration successful! Please log in with your email and password.",
                        "success",
                    )
                    return redirect(url_for("login"))

        for error in errors:
            flash(error, "error")
        return render_template("register.html", form_data=form_data), 400

    return render_template("register.html", form_data=form_data)


@app.route("/login", methods=["GET", "POST"])
def login():
    """Handle student login using Werkzeug hash verification and Flask sessions."""
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    email_value = ""

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        email_value = email

        if not email or not password:
            flash("Please enter both your email address and password.", "error")
            return render_template("login.html", email_value=email_value), 400

        db = get_db()
        user = db.execute(
            """
            SELECT user_id, name, email, password_hash
            FROM users
            WHERE email = ?
            """,
            (email,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email address or password.", "error")
            return render_template("login.html", email_value=email_value), 401

        # Reset session on login to prevent session fixation and rotate CSRF token.
        session.clear()
        session["user_id"] = user["user_id"]
        session["user_name"] = user["name"]
        session["user_email"] = user["email"]
        session["csrf_token"] = secrets.token_urlsafe(32)

        return redirect(url_for("dashboard"))

    return render_template("login.html", email_value=email_value)


@app.route("/logout", methods=["POST"])
def logout():
    """Log the student out by clearing the Flask session."""
    session.clear()
    flash("You have been logged out successfully.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard", methods=["GET"])
@login_required_page
def dashboard():
    """Render the authenticated student's dashboard."""
    user = g.user
    total_calculations = count_user_calculations(user["user_id"])
    return render_template(
        "dashboard.html",
        user=user,
        total_calculations=total_calculations,
    )


# ---------------------------------------------------------------------------
# API Routes (Calculator, History, Export)
# ---------------------------------------------------------------------------


@app.route("/subtract", methods=["POST"])
@login_required_api
def subtract():
    """Perform A - B subtraction on the server and save the result to SQLite."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify({"error": "Invalid JSON request body."}),
            400,
        )

    try:
        dec1 = parse_finite_number(payload.get("num1"), "First Number (A)")
        dec2 = parse_finite_number(payload.get("num2"), "Second Number (B)")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    # Perform exact decimal subtraction before converting to finite IEEE float.
    dec_result = dec1 - dec2
    if not dec_result.is_finite():
        return jsonify({"error": "Result is not a finite number."}), 400

    try:
        num1_float = 0.0 if dec1 == 0 else float(dec1)
        num2_float = 0.0 if dec2 == 0 else float(dec2)
        result_float = 0.0 if dec_result == 0 else float(dec_result)
    except OverflowError:
        return jsonify({"error": "Result exceeds the supported numeric range."}), 400

    if not (
        math.isfinite(num1_float)
        and math.isfinite(num2_float)
        and math.isfinite(result_float)
    ):
        return jsonify({"error": "Result exceeds the supported numeric range."}), 400

    user_id = g.user["user_id"]
    created_at = utc_now_str()

    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO calculations (user_id, num1, num2, result, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, num1_float, num2_float, result_float, created_at),
    )
    db.commit()

    calculation_id = cursor.lastrowid
    total_calculations = count_user_calculations(user_id)

    record = {
        "calculation_id": calculation_id,
        "user_id": user_id,
        "num1": num1_float,
        "num2": num2_float,
        "result": result_float,
        "num1_display": format_number(num1_float),
        "num2_display": format_number(num2_float),
        "result_display": format_number(result_float),
        "created_at": created_at,
    }

    return (
        jsonify(
            {
                "calculation": record,
                "result": result_float,
                "result_display": record["result_display"],
                "total_calculations": total_calculations,
                "message": "Calculation completed and saved.",
            }
        ),
        201,
    )


@app.route("/history", methods=["GET"])
@login_required_api
def history():
    """Return the logged-in student's personal calculation history as JSON."""
    user_id = g.user["user_id"]
    search_query = request.args.get("q", "").strip()
    items = fetch_user_calculations(user_id, search_query)
    total_calculations = count_user_calculations(user_id)

    return jsonify(
        {
            "calculations": items,
            "total_calculations": total_calculations,
            "filtered_count": len(items),
            "query": search_query,
        }
    )


@app.route("/history/<int:calculation_id>", methods=["DELETE"])
@login_required_api
def delete_history_item(calculation_id: int):
    """Delete a calculation only if it belongs to the logged-in student."""
    user_id = g.user["user_id"]
    db = get_db()
    cursor = db.execute(
        """
        DELETE FROM calculations
        WHERE calculation_id = ? AND user_id = ?
        """,
        (calculation_id, user_id),
    )
    db.commit()

    if cursor.rowcount == 0:
        return (
            jsonify({"error": "Calculation record not found."}),
            404,
        )

    total_calculations = count_user_calculations(user_id)
    return jsonify(
        {
            "deleted_id": calculation_id,
            "total_calculations": total_calculations,
            "message": "Calculation deleted successfully.",
        }
    )


@app.route("/export", methods=["GET"])
@login_required_page
def export_history():
    """Export the logged-in student's calculation history as a downloadable CSV."""
    user_id = g.user["user_id"]
    search_query = request.args.get("q", "").strip()
    items = fetch_user_calculations(user_id, search_query)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Calculation ID",
            "First Number (A)",
            "Second Number (B)",
            "Result (A - B)",
            "Date and Time (UTC)",
        ]
    )

    for item in items:
        writer.writerow(
            [
                item["calculation_id"],
                item["num1_display"],
                item["num2_display"],
                item["result_display"],
                item["created_at"],
            ]
        )

    csv_data = output.getvalue()
    filename = "mathhub_history_filtered.csv" if search_query else "mathhub_history.csv"
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------


@app.errorhandler(HTTPException)
def handle_http_exception(exc: HTTPException):
    """Return JSON errors for API routes and clean HTML redirects for pages."""
    if wants_json_response():
        return jsonify({"error": exc.description}), exc.code or 500
    flash(exc.description or "An unexpected error occurred.", "error")
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.errorhandler(Exception)
def handle_unexpected_exception(exc: Exception):
    """Avoid leaking tracebacks on unexpected errors."""
    app.logger.exception("Unhandled exception: %s", exc)
    if wants_json_response():
        return jsonify({"error": "An internal server error occurred."}), 500
    flash("Something went wrong on the server. Please try again.", "error")
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# Ensure the SQLite database exists when imported by Flask CLI or WSGI servers.
init_db()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
