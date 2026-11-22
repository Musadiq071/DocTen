import hashlib
import hmac
import os
import secrets


def generate_api_key() -> str:
    """Generate a cryptographically secure API key."""
    return f"dt_live_{secrets.token_urlsafe(32)}"


def hash_api_key(api_key: str) -> str:
    """Compute a keyed digest for database storage."""
    pepper = os.environ["API_KEY_PEPPER"].encode("utf-8")

    return hmac.new(
        pepper,
        api_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_api_key(api_key: str, stored_hash: str) -> bool:
    """Compare an API key against its stored digest."""
    calculated_hash = hash_api_key(api_key)

    return hmac.compare_digest(calculated_hash, stored_hash)