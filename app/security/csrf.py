import secrets
from hmac import compare_digest
from flask import session, request, abort

def generate_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"]  = secrets.token_urlsafe(32)

    return session["csrf_token"]

def validate_csrf_token() -> None:
    expected = session.get("csrf_token")

    provided = (
        request.headers.get("X-CSRF-Token")
        or request.form.get("csrf_token")

    )
    if not provided or not expected:
        abort(403)
    if not compare_digest(
        expected.encode('utf-8'),
        provided.encode("utf-8")):
        abort(403)