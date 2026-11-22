import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Client, APIKey
from app.security.api_keys import generate_api_key, hash_api_key


def rotate_api_key(client_name: str):
    new_key = generate_api_key()
    now = datetime.now(timezone.utc)

    with SessionLocal.begin() as session:
        clients = session.scalars(
            select(Client).where(Client.name == client_name)
        ).all()

        if len(clients) != 1:
            raise ValueError(
                f"Expected exactly one client named {client_name!r}; "
                f"found {len(clients)}. No keys changed."
            )

        client = clients[0]

        old_keys = session.scalars(
            select(APIKey).where(
                APIKey.client_id == client.id,
                APIKey.revoked_at.is_(None),
            )
        ).all()

        for key in old_keys:
            key.revoked_at = now

        session.add(
            APIKey(
                client_id=client.id,
                name="replacement",
                key_hash=hash_api_key(new_key),
                expires_at=now + timedelta(days=90),
            )
        )

    print("API key rotated successfully.")
    print("New API key (save securely; displayed once):")
    print(new_key)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python rotate_api_key.py <client_name>")

    rotate_api_key(sys.argv[1])