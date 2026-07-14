from flask import Flask
from flasgger import Swagger

def create_app():
    app = Flask(__name__)
    
    # Configure Swagger UI specifications
    app.config['SWAGGER'] = {
        'title': 'DocTen API - Document Generation Engine',
        'uiversion': 3
    }
    Swagger(app)
    
    # Register blueprints
    from app.routes import pdf_bp
    app.register_blueprint(pdf_bp)
    
    return app