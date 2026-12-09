import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


class PasswordService:
    """Argon2id hashing with a random salt per password."""

    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        self._dummy_hash = self.unusable_hash()

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def unusable_hash(self) -> str:
        """Hash of a discarded random value: no password can match it."""
        return self._hasher.hash(secrets.token_urlsafe(32))

    def verify(self, password_hash: str | None, password: str) -> bool:
        """Always performs one Argon2 verification, even when there is no account."""
        try:
            self._hasher.verify(password_hash or self._dummy_hash, password)
        except (VerificationError, InvalidHashError):
            return False
        return password_hash is not None
