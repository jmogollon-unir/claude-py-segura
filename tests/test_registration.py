import pytest

from app.models import Role, User
from tests.conftest import EMAIL, PASSWORD, bearer, login, register


def test_register_creates_a_client_that_can_sign_in(client):
    assert register(client).status_code == 202

    token = login(client).json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=bearer(token)).json()

    assert me["email"] == EMAIL
    assert me["name"] == "Ana García"
    assert me["role"] == "client"
    assert me["organization_id"] is None
    assert "password_hash" not in me


def test_role_cannot_be_chosen_when_registering(client, db_all):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": EMAIL, "name": "Ana", "password": PASSWORD, "role": "global_admin"},
    )

    assert response.status_code == 422
    assert not [user for user in db_all(User) if user.email == EMAIL]


def test_existing_email_gets_the_same_answer_and_a_notice(client, mailbox, db_all):
    first = register(client)
    second = register(client, email=EMAIL.upper(), password="Otra-Clave-Larga-9")

    assert (first.status_code, first.json()) == (second.status_code, second.json())
    assert [u.role for u in db_all(User) if u.email == EMAIL] == [Role.CLIENT]
    assert [m.subject for m in mailbox.messages_to(EMAIL)] == [
        "Bienvenido a TicketFlow",
        "Intento de registro en TicketFlow",
    ]
    assert login(client).status_code == 200
    assert login(client, password="Otra-Clave-Larga-9").status_code == 401


@pytest.mark.parametrize(
    "password",
    [
        "Corta-1a",
        "sinmayusculas-123",
        "SINMINUSCULAS-123",
        "Sin-Numeros-Aqui",
        "Aaaaaaaaaaa1",
        "Password-123456",
        "Garcia-García-2026",
        "Mi-correo-ana-2026",
    ],
)
def test_weak_passwords_are_rejected_by_the_server(client, db_all, password):
    response = register(client, password=password)

    assert response.status_code == 422
    assert response.json()["problems"]
    assert password not in response.text
    assert not [user for user in db_all(User) if user.email == EMAIL]


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "no-es-un-correo", "name": "Ana", "password": PASSWORD},
        {"email": EMAIL, "name": "   ", "password": PASSWORD},
        {"email": EMAIL, "name": "Ana", "password": "Aa1-" * 40},
    ],
)
def test_malformed_input_is_rejected(client, payload):
    assert client.post("/api/v1/auth/register", json=payload).status_code == 422


def test_registration_is_rate_limited_per_address(client, settings):
    for index in range(settings.registration_max_per_ip):
        assert register(client, email=f"user{index}@example.com").status_code == 202

    assert register(client, email="one-more@example.com").status_code == 429
