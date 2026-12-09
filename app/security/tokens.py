import hashlib
import hmac
import secrets

# 32 symbols without the look-alikes 0/O and 1/I: 8 characters give 40 bits.
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
RECOVERY_CODE_LENGTH = 8


def new_access_token() -> str:
    return secrets.token_urlsafe(32)


def hash_access_token(token: str) -> str:
    """A plain digest is enough: the token carries 256 bits of entropy."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_recovery_code() -> str:
    return "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))


def hash_recovery_code(secret_key: str, user_id: int, code: str) -> str:
    """Keyed digest, so a short code cannot be brute-forced from the stored value alone."""
    normalized = code.replace("-", "").replace(" ", "").upper()
    message = f"recovery:{user_id}:{normalized}".encode()
    return hmac.new(secret_key.encode(), message, hashlib.sha256).hexdigest()
