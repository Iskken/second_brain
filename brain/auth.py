import hmac
import os


def matches(name, given):
    """Compare a given secret with an environment variable. An unset variable never matches."""
    secret = os.environ.get(name, "")
    return bool(secret) and hmac.compare_digest(secret.encode(), (given or "").encode())
