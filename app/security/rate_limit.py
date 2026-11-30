import os

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/2",
    default_limits=["120 per minute"],
    key_prefix="docten:ratelimit",
    headers_enabled=False,
)