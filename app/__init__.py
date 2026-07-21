"""
Application Factory
Initializes Flask app instance, configure global tools, and registers blueprints.
"""
from flask import Flask, jsonify
from flasgger import Swagger
from app.routes import pdf_bp


def create_app() -> Flask:
    """
    Constructs and configures the Flask Core Instance.
    """
    app = Flask(__name__)
    
    # Swagger API Interactive Documentation configuration setup
    app.config['SWAGGER'] = {
        'title': 'DocTen PDF Creation Workspace',
        'uiversion': 3
    }
    Swagger(app)
    
    # Dynamic blueprints registration
    app.register_blueprint(pdf_bp)
    
    # --- Step 1: Centralized JSON Error Handlers ---
    @app.errorhandler(404)
    def handle_404(error):
        return jsonify({
            "status": "error",
            "error_code": "NOT_FOUND",
            "message": "The requested API endpoint or resource does not exist."
        }), 404

    @app.errorhandler(405)
    def handle_405(error):
        return jsonify({
            "status": "error",
            "error_code": "METHOD_NOT_ALLOWED",
            "message": "The HTTP method used is not allowed for this endpoint."
        }), 405

    @app.errorhandler(500)
    def handle_500(error):
        return jsonify({
            "status": "error",
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected server error occurred while processing your request."
        }), 500
    
    return app