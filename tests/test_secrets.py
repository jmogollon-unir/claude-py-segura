import logging

import pytest

from app.models import User
from tests.conftest import (
    EMAIL,
    NEW_PASSWORD,
    PASSWORD,
    SEED_PASSWORD,
    confirm,
    login,
    register,
    request_code,
)


def test_passwords_are_stored_as_salted_argon2id(client, db_all):
    register(client)
    register(client, email="otra@example.com", name="Otra")

    hashes = [u.password_hash for u in db_all(User)]

    assert all(value.startswith("$argon2id$") for value in hashes)
    assert len(set(hashes)) == len(hashes)  # includes the seeded users, same password
    assert not any(PASSWORD in value or SEED_PASSWORD in value for value in hashes)


def test_secrets_never_reach_the_logs(client, mailbox, caplog):
    caplog.set_level(logging.DEBUG)
    register(client)
    token = login(client).json()["access_token"]
    login(client, password="Equivocada-Clave-1")
    code = request_code(client, mailbox)
    confirm(client, code)

    for secret in (PASSWORD, NEW_PASSWORD, "Equivocada-Clave-1", token, code):
        assert secret not in caplog.text
        assert secret not in repr(mailbox.messages_to(EMAIL))


@pytest.mark.parametrize(
    "body",
    [
        {"email": EMAIL, "password": "Secreta-123-" * 20},
        {"email": EMAIL, "password": "Secreta-123-visible", "extra": "x"},
        {"password": "Secreta-123-visible"},
    ],
)
def test_validation_errors_do_not_echo_input(client, body):
    response = client.post("/api/v1/auth/login", json=body)

    assert response.status_code == 422
    assert "Secreta-123" not in response.text
