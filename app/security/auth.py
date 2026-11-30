import uuid
from flask import session
from app.models import User
from app.security.csrf import validate_csrf_token
from datetime import datetime, timezone
from functools import wraps

from flask import g, jsonify, request
from sqlalchemy import select

from app.database import SessionLocal
from app.models import APIKey
from app.security.api_keys import hash_api_key


def require_api_key(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        authorization = request.headers.get("Authorization", "")

        scheme, separator, token = authorization.partition(" ")

        if (
            separator != " "
            or scheme.lower() != "bearer"
            or not token
            or token != token.strip()
        ):
            return jsonify({"error": "Valid Bearer token required"}), 401

        key_hash = hash_api_key(token)

        with SessionLocal() as session:
            api_key = session.scalar(
                select(APIKey).where(APIKey.key_hash == key_hash)
            )

            if api_key is None:
                return jsonify({"error": "Invalid API key"}), 401

            now = datetime.now(timezone.utc)

            if api_key.revoked_at is not None:
                return jsonify({"error": "API key revoked"}), 401

            if api_key.expires_at is not None and api_key.expires_at <= now:
                return jsonify({"error": "API key expired"}), 401

            g.client_id = api_key.client_id

        return view(*args, **kwargs)

    return wrapper

def require_auth(view):
    @wraps(view)
    def wrapper(*args, **kwargs):


        if "Authorization" in request.headers:
            return require_api_key(view)(*args, **kwargs)


        user_id = session.get("user_id")

        if not user_id:
            return jsonify({"error": "Authentication required"}), 401

        with SessionLocal() as db:
            user = db.get(User, uuid.UUID(user_id))

            if user is None or not user.is_active:
                session.clear()
                return jsonify({"error": "Invalid session"}), 401

            g.client_id = user.client_id


        if request.method not in ("GET", "HEAD", "OPTIONS"):
            validate_csrf_token()

        return view(*args, **kwargs)

    return wrapper