import hashlib
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import update

from app.models import SessionToken, User
from tests.conftest import EMAIL, SEED_PASSWORD, bearer, login, register


def test_login_issues_a_random_expiring_token(client):
    register(client)

    first, second = login(client).json(), login(client).json()

    assert first["token_type"] == "bearer"
    assert first["expires_at"] == "2026-12-09T13:00:00Z"
    assert len(first["access_token"]) >= 43
    assert first["access_token"] != second["access_token"]


def test_only_the_token_hash_is_stored(client, db_all):
    register(client)
    token = login(client).json()["access_token"]

    stored = db_all(SessionToken)

    assert [row.token_hash for row in stored] == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in repr([vars(row) for row in stored])


def test_wrong_password_and_unknown_email_are_indistinguishable(client, app, monkeypatch):
    register(client)
    verified = []
    original = app.state.passwords.verify
    monkeypatch.setattr(
        app.state.passwords,
        "verify",
        lambda stored, password: verified.append(stored) or original(stored, password),
    )

    wrong = login(client, password="Equivocada-Clave-1")
    unknown = login(client, email="nadie@example.com")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Correo o contraseña incorrectos."}
    # Both paths run a verification; the unknown one uses the dummy hash.
    assert len(verified) == 2 and verified[1] is None


def test_inactive_account_cannot_sign_in_or_keep_its_session(client, app):
    register(client)
    token = login(client).json()["access_token"]
    with app.state.session_factory() as session:
        session.execute(update(User).where(User.email == EMAIL).values(is_active=False))
        session.commit()

    assert login(client).json() == {"detail": "Correo o contraseña incorrectos."}
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_me_requires_a_valid_token(client):
    for headers in ({}, bearer("inventado"), {"Authorization": "Basic YTpi"}):
        response = client.get("/api/v1/auth/me", headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_tokens_expire(client, clock, settings):
    register(client)
    token = login(client).json()["access_token"]
    clock.advance(minutes=settings.access_token_ttl_minutes - 1)
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200

    clock.advance(minutes=1)

    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_logout_revokes_only_that_token(client):
    register(client)
    first = login(client).json()["access_token"]
    second = login(client).json()["access_token"]

    assert client.post("/api/v1/auth/logout", headers=bearer(first)).status_code == 204

    assert client.get("/api/v1/auth/me", headers=bearer(first)).status_code == 401
    assert client.post("/api/v1/auth/logout", headers=bearer(first)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer(second)).status_code == 200


def test_concurrent_requests_share_the_in_memory_database_safely(client):
    def sign_in_and_read(_):
        response = login(client, email="root@example.com", password=SEED_PASSWORD)
        assert response.status_code == 200, response.text
        headers = bearer(response.json()["access_token"])
        return client.get("/api/v1/auth/me", headers=headers).status_code

    # Successful logins are not counted against the limits.
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(sign_in_and_read, range(40))) == [200] * 40
