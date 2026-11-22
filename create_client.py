import sys
from datetime import datetime, timedelta, timezone

from app.database import SessionLocal
from app.models import Client, APIKey
from app.security.api_keys import generate_api_key, hash_api_key


def create_client(name: str):
    api_key = generate_api_key()

    with SessionLocal.begin() as session:
        client = Client(name=name)
        session.add(client)
        session.flush()

        key = APIKey(
            client_id=client.id,
            name="default",
            key_hash=hash_api_key(api_key),
            expires_at=datetime.now(timezone.utc) + timedelta(days=90),
        )
        session.add(key)

    print(f"Client created: {name}")
    print(f"Client ID: {client.id}")
    print("API key (displayed once):")
    print(api_key)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        sys.exit("Usage: python create_client.py <client_name>")

    create_client(sys.argv[1].strip())