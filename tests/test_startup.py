import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.models import Organization, Role, User
from tests.conftest import BASE_URL, login


def test_fixtures_are_loaded_with_every_role(db_all):
    users = db_all(User)

    assert {user.role for user in users} == set(Role)
    assert len(db_all(Organization)) == 2


def test_without_seed_password_fixture_accounts_cannot_sign_in():
    app = create_app(Settings())
    with TestClient(app, base_url=BASE_URL) as client:
        assert login(client, email="root@example.com").status_code == 401


def test_weak_seed_password_stops_startup():
    app = create_app(Settings(seed_password="debil"))

    with pytest.raises(ValueError, match="too weak"):
        with TestClient(app):
            pass


def test_settings_are_read_from_the_environment():
    settings = Settings.from_env(
        {
            "TICKETFLOW_SECRET_KEY": "s" * 40,
            "TICKETFLOW_ACCESS_TOKEN_TTL_MINUTES": "5",
            "TICKETFLOW_SEED_PASSWORD": "",
        }
    )

    assert settings.access_token_ttl_minutes == 5
    assert settings.seed_password is None
    assert "ssss" not in repr(settings)


def test_short_secret_key_is_rejected_without_echoing_it():
    with pytest.raises(ValidationError) as caught:
        Settings.from_env({"TICKETFLOW_SECRET_KEY": "demasiado-corta"})

    assert "demasiado-corta" not in str(caught.value)
