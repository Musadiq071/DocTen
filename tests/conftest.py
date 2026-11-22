
"""Shared pytest fixtures for API tests."""

import os

import pytest
from sqlalchemy import text

# Fail before importing application modules if test configuration is unsafe.
database_url = os.environ.get("DATABASE_URL", "")

if not database_url:
    raise RuntimeError("DATABASE_URL must be set for pytest")

if not database_url.split("?", 1)[0].endswith("/docten_test"):
    raise RuntimeError("Tests must use the docten_test database")

if not os.environ.get("API_KEY_PEPPER"):
    raise RuntimeError("API_KEY_PEPPER must be set for pytest")

from app import create_app
from app.database import Base, SessionLocal, engine
from app.models import APIKey, Client, Job
from app.security.api_keys import hash_api_key


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    """Create missing tables in the isolated test database."""
    with engine.connect() as connection:
        database_name = connection.execute(
            text("SELECT current_database()")
        ).scalar_one()

        if database_name != "docten_test":
            raise RuntimeError("Refusing to use non-test database")

    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def app():
    application = create_app()
    application.config["TESTING"] = True
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers():
    """Create a separate authenticated client for each test."""
    token = "dt_test_pytest_key_" + os.urandom(16).hex()

    with SessionLocal.begin() as session:
        test_client = Client(name="Pytest Client")
        session.add(test_client)
        session.flush()

        client_id = test_client.id

        session.add(
            APIKey(
                client_id=client_id,
                name="Pytest API Key",
                key_hash=hash_api_key(token),
            )
        )

    yield {"Authorization": f"Bearer {token}"}

    with SessionLocal.begin() as session:
        session.query(Job).filter(
            Job.client_id == client_id
        ).delete()

        session.query(APIKey).filter(
            APIKey.client_id == client_id
        ).delete()

        session.query(Client).filter(
            Client.id == client_id
        ).delete()
