"""
Application Factory
Initializes the Flask application, configures global tools,
and registers blueprints.
"""

from flasgger import Swagger
from flask import Flask, jsonify

from app.routes import pdf_bp


def create_app() -> Flask:
    """Create and configure the Flask application."""

    app = Flask(__name__)

    # Reject oversized requests before loading them into memory.
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

    app.config["SWAGGER"] = {
        "title": "DocTen PDF Creation Workspace",
        "uiversion": 3,
    }
    Swagger(app)

    app.register_blueprint(pdf_bp)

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

    return app