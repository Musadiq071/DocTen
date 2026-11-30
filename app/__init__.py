# Application Configuration
from flasgger import Swagger
from flask import Flask, jsonify
from app.security.rate_limit import limiter
import os
from datetime import timedelta
from flask_session import Session
from redis import Redis

from werkzeug.middleware.proxy_fix import ProxyFix

def create_app() -> Flask:
    from app.routes import pdf_bp
    from app.security.browser_auth import auth_bp

    app = Flask(__name__)

    if os.getenv("TRUST_PROXY", 'false').lower() == "true":
        app.wsgi_app=ProxyFix(
            app.wsgi_app,
            x_for=1,
            x_proto=1,
        )

    app.config.update(
        SECRET_KEY=os.environ["SECRET_KEY"],
        SESSION_TYPE="redis",
        SESSION_REDIS=Redis.from_url(
        os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/1"
    ),
        SESSION_PERMANENT=True,
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        SESSION_COOKIE_NAME="docten_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=(
            os.getenv("SESSION_COOKIE_SECURE", "true").lower() == "true"
        ),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_KEY_PREFIX="docten:session:",
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    Session(app)
    limiter.init_app(app)
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

    app.config["SWAGGER"] = {
        "title": "DocTen PDF Creation Workspace",
        "uiversion": 3,
    }
    Swagger(app)

    app.register_blueprint(pdf_bp)
    app.register_blueprint(auth_bp)

    @app.errorhandler(404)
    def handle_404(error):
        return jsonify({
            "status": "error",
            "error_code": "NOT_FOUND",
            "message": (
                "The requested API endpoint or resource "
                "does not exist."
            ),
        }), 404

    @app.errorhandler(405)
    def handle_405(error):
        return jsonify({
            "status": "error",
            "error_code": "METHOD_NOT_ALLOWED",
            "message": (
                "The HTTP method used is not allowed "
                "for this endpoint."
            ),
        }), 405

    @app.errorhandler(413)
    def handle_413(error):
        return jsonify({
            "status": "error",
            "error_code": "PAYLOAD_TOO_LARGE",
            "message": (
                "The uploaded file exceeds the 5 MB limit."
            ),
        }), 413

    @app.errorhandler(500)
    def handle_500(error):
        return jsonify({
            "status": "error",
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": (
                "An unexpected server error occurred "
                "while processing your request."
            ),
        }), 500

    @app.errorhandler(429)
    def handle_429(error):
        return jsonify({
            "status": "error",
            "error_code": "RATE_LIMIT_EXCEEDED",
            "error": "Too many requests. Please try again later."
        }), 429

    return app