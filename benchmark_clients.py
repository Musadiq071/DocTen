import json
import uuid
from datetime import datetime, timedelta, timezone

from app.database import SessionLocal
from app.models import Client, APIKey
from app.security.api_keys import generate_api_key, hash_api_key

clients = []
run_id = uuid.uuid4().hex[:8]

with SessionLocal.begin() as session:
    for i in range(1, 11):
        name = f"benchmark-{run_id}-{i}"
        token = generate_api_key()

        client = Client(name=name)
        session.add(client)
        session.flush()

        session.add(
            APIKey(
                client_id=client.id,
                name="benchmark",
                key_hash=hash_api_key(token),
                expires_at=datetime.now(timezone.utc)
                + timedelta(hours=24),
            )
        )

        clients.append({
            "name": name,
            "client_id": str(client.id),
            "api_key": token,
        })

with open("/tmp/benchmark_keys.json", "w") as file:
    json.dump(clients, file, indent=2)

print(f"Successfully created {len(clients)} benchmark clients.")