"""Shared pytest fixtures for API tests."""

import pytest

from app import create_app


@pytest.fixture
def app():
    """Create a Flask application configured for testing."""

    application = create_app()
    application.config.update({
        "TESTING": True,
    })

    yield application


@pytest.fixture
def client(app):
    """Provide a Flask test client."""

    return app.test_client()