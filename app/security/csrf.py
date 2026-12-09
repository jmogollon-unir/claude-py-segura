import hashlib
import hmac
import secrets


def _sign(secret_key: str, message: str) -> str:
    return hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()


def _same(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode(), right.encode())


def new_anonymous_token(secret_key: str) -> str:
    nonce = secrets.token_urlsafe(32)
    return f"{nonce}.{_sign(secret_key, 'csrf-anonymous:' + nonce)}"


def is_signed_anonymous_token(secret_key: str, token: str) -> bool:
    nonce, _, signature = token.partition(".")
    return _same(signature, _sign(secret_key, "csrf-anonymous:" + nonce))


def anonymous_token_matches(secret_key: str, cookie: str, submitted: str) -> bool:
    """Signed double-submit check for forms used before signing in."""
    return _same(cookie, submitted) and is_signed_anonymous_token(secret_key, cookie)


def session_csrf_token(secret_key: str, access_token: str) -> str:
    """Token bound to one session for forms used after signing in."""
    return _sign(secret_key, "csrf-session:" + access_token)


def session_token_matches(secret_key: str, access_token: str, submitted: str) -> bool:
    return _same(session_csrf_token(secret_key, access_token), submitted)
