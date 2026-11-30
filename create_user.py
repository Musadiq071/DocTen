import uuid
from getpass import getpass

from sqlalchemy import select
from email_validator import validate_email, EmailNotValidError

from app.database import SessionLocal
from app.models import Client, User
from app.security.passwords import hash_password


def create_user():
    try:
        client_id = uuid.UUID(input("Client ID: ").strip())

        email = validate_email(
            input("Email: ").strip(),
            check_deliverability=False,
        ).normalized.lower()

    except (ValueError, EmailNotValidError):
        print("Invalid client ID or email.")
        return

    password = getpass("Password: ")
    confirm_password = getpass("Confirm password: ")

    if len(password) < 12:
        print("Password must contain at least 12 characters.")
        return

    if password != confirm_password:
        print("Passwords do not match.")
        return

    with SessionLocal.begin() as session:
        client = session.get(Client, client_id)

        if client is None:
            print("Client does not exist.")
            return

        existing_user = session.scalar(
            select(User).where(User.email == email)
        )

        if existing_user is not None:
            print("User already exists.")
            return

        user = User(
            client_id=client.id,
            email=email,
            password_hash=hash_password(password),
            is_active=True,
        )

        session.add(user)

    print(f"User created successfully: {email}")


if __name__ == "__main__":
    create_user()