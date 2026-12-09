from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.services.email import InMemoryEmailSender

SEED_PASSWORD = "Sembrado-Seguro-2026"
PASSWORD = "Correcta-Batería-42"
NEW_PASSWORD = "Distinta-Montaña-77"
EMAIL = "ana@example.com"
BASE_URL = "https://testserver"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 12, 0, 0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def mailbox() -> InMemoryEmailSender:
    return InMemoryEmailSender()


@pytest.fixture
def settings() -> Settings:
    return Settings(secret_key="k" * 48, seed_password=SEED_PASSWORD)


@pytest.fixture
def app(settings, mailbox, clock):
    return create_app(settings, mailbox, clock)


@pytest.fixture
def client(app):
    with TestClient(app, base_url=BASE_URL) as test_client:
        yield test_client


@pytest.fixture
def db_all(app, client):
    """Reads every row of a model."""

    def read(model):
        with app.state.session_factory() as session:
            return list(session.scalars(select(model)))

    return read


def register(client, email=EMAIL, password=PASSWORD, name="Ana García"):
    return client.post(
        "/api/v1/auth/register", json={"email": email, "name": name, "password": password}
    )


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def request_code(client, mailbox, email=EMAIL) -> str:
    response = client.post("/api/v1/auth/password-recovery", json={"email": email})
    assert response.status_code == 202
    return mailbox.messages_to(email)[-1].code


def confirm(client, code, email=EMAIL, new_password=NEW_PASSWORD):
    return client.post(
        "/api/v1/auth/password-recovery/confirm",
        json={"email": email, "code": code, "new_password": new_password},
    )


# Identifiers produced by loading fixtures/ into an empty database.
ACME, GLOBEX = 1, 2
ROOT_ID, LUCIA_ID, MARCOS_ID, ELENA_ID, PABLO_ID, NURIA_ID, DIEGO_ID = range(1, 8)
ROOT = "root@example.com"
ACME_ADMIN = "lucia@acme.example.com"
ACME_AGENT = "marcos@acme.example.com"
ACME_CLIENT = "elena@acme.example.com"
GLOBEX_ADMIN = "pablo@globex.example.com"
GLOBEX_CLIENT = "diego@globex.example.com"
INVITEE = "nueva@example.com"


def headers_for(client, email, password=SEED_PASSWORD) -> dict[str, str]:
    response = login(client, email=email, password=password)
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


def invite(client, headers, email=INVITEE, role="agent", organization=ACME):
    return client.post(
        f"/api/v1/organizations/{organization}/invitations",
        headers=headers,
        json={"email": email, "role": role},
    )


def invitation_token(mailbox, email=INVITEE) -> str:
    return mailbox.messages_to(email)[-1].link.split("#token=")[1]


def accept(client, token, name="Nora Gil", password=PASSWORD, **extra):
    return client.post(
        "/api/v1/invitations/accept",
        json={"token": token, "name": name, "password": password, **extra},
    )
