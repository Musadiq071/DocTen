from flask import (
    Blueprint, render_template, request,
    session, redirect, url_for, current_app
)
from sqlalchemy import select

from app.database import SessionLocal
from app.models import User
from app.security.passwords import (
    hash_password,
    verify_password,
)
from app.security.csrf import (
    generate_csrf_token,
    validate_csrf_token,
)
from app.security.rate_limit import limiter


auth_bp = Blueprint("auth", __name__)

DUMMY_PASSWORD_HASH = hash_password("dummy-password-not-for-login")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute; 30 per hour", methods=["POST"])
def login():
    if request.method == "GET":
        return render_template(
            "login.html",
            csrf_token=generate_csrf_token(),
        )

    validate_csrf_token()

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if len(email) > 254 or len(password) > 256:
        return render_template(
            "login.html",
            error="Invalid email or password",
            csrf_token=generate_csrf_token(),
        ), 401

    with SessionLocal() as db:
        user = db.scalar(
            select(User).where(User.email == email)
        )

        password_hash = (
            user.password_hash
            if user is not None
            else DUMMY_PASSWORD_HASH
        )

        password_valid = verify_password(
            password,
            password_hash,
        )

        if (
            user is None
            or not user.is_active
            or not password_valid
        ):
            return render_template(
                "login.html",
                error="Invalid email or password",
                csrf_token=generate_csrf_token(),
            ), 401

        session.clear()
        session["user_id"] = str(user.id)
        session.permanent = True

        current_app.session_interface.regenerate(session)

    return redirect(url_for("pdf.index"))


@auth_bp.route("/logout", methods=["POST"])
def logout():
    validate_csrf_token()
    session.clear()

    return redirect(url_for("auth.login"))