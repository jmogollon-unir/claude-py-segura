import hmac
import re

from app.models import RecoveryCode
from app.services import auth as auth_service
from tests.conftest import (
    EMAIL,
    NEW_PASSWORD,
    PASSWORD,
    bearer,
    confirm,
    login,
    register,
    request_code,
)

INVALID = {"detail": "El código no es válido o ha caducado."}


def test_code_resets_the_password_and_closes_every_session(client, mailbox):
    register(client)
    token = login(client).json()["access_token"]
    code = request_code(client, mailbox)
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{8}", code)

    assert confirm(client, code).status_code == 200

    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401
    assert login(client, password=PASSWORD).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200


def test_code_works_only_once(client, mailbox):
    register(client)
    code = request_code(client, mailbox)
    assert confirm(client, code).status_code == 200

    again = confirm(client, code, new_password="Tercera-Clave-Larga-5")

    assert (again.status_code, again.json()) == (400, INVALID)


def test_code_expires(client, mailbox, clock, settings):
    register(client)
    code = request_code(client, mailbox)

    clock.advance(minutes=settings.recovery_code_ttl_minutes)

    assert confirm(client, code).json() == INVALID


def test_code_is_stored_only_as_a_keyed_hash(client, mailbox, db_all):
    register(client)
    code = request_code(client, mailbox)

    stored = db_all(RecoveryCode)[0]

    assert len(stored.code_hash) == 64
    assert code not in stored.code_hash


def test_comparison_is_constant_time(client, mailbox, monkeypatch):
    register(client)
    code = request_code(client, mailbox)
    calls = []

    class SpyHmac:
        @staticmethod
        def compare_digest(left, right):
            calls.append((left, right))
            return hmac.compare_digest(left, right)

    monkeypatch.setattr(auth_service, "hmac", SpyHmac)

    confirm(client, "ZZZZZZZZ")
    confirm(client, code, email="nadie@example.com")

    # Compared for existing and unknown accounts alike, always hash against hash.
    assert [(len(a), len(b)) for a, b in calls] == [(64, 64), (64, 64)]


def test_code_dies_after_too_many_wrong_guesses(client, mailbox, settings):
    register(client)
    code = request_code(client, mailbox)
    for _ in range(settings.recovery_code_max_attempts):
        assert confirm(client, "ZZZZZZZZ").json() == INVALID

    assert confirm(client, code).json() == INVALID


def test_a_new_code_invalidates_the_previous_one(client, mailbox):
    register(client)
    old = request_code(client, mailbox)
    new = request_code(client, mailbox)

    assert confirm(client, old).json() == INVALID
    assert confirm(client, new).status_code == 200


def test_weak_new_password_leaves_the_code_usable(client, mailbox):
    register(client)
    code = request_code(client, mailbox)

    assert confirm(client, code, new_password="corta").status_code == 422
    assert confirm(client, code, new_password="García-García-2026").status_code == 422
    assert confirm(client, code).status_code == 200


def test_code_belongs_to_one_account(client, mailbox):
    register(client)
    register(client, email="otro@example.com", name="Otro")
    code = request_code(client, mailbox)

    assert confirm(client, code, email="otro@example.com").json() == INVALID


def test_unknown_email_gets_the_same_answer_and_no_message(client, mailbox):
    register(client)
    known = client.post("/api/v1/auth/password-recovery", json={"email": EMAIL})
    unknown = client.post(
        "/api/v1/auth/password-recovery", json={"email": "nadie@example.com"}
    )

    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert mailbox.messages_to("nadie@example.com") == []


def test_code_requests_are_rate_limited(client, mailbox, settings):
    register(client)
    for _ in range(settings.recovery_max_requests):
        request_code(client, mailbox)

    response = client.post("/api/v1/auth/password-recovery", json={"email": EMAIL})

    assert response.status_code == 429


def test_recovery_lifts_a_login_block(client, mailbox):
    register(client)
    for _ in range(5):
        login(client, password="Equivocada-Clave-1")
    confirm(client, request_code(client, mailbox))

    assert login(client, password=NEW_PASSWORD).status_code == 200
