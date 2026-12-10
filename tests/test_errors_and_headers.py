import json
import logging

import pytest

from app.services.auth import AuthService
from app.services.tickets import TicketService
from tests.conftest import ACME_ADMIN, ACME_CLIENT, SEED_PASSWORD, headers_for, register
from tests.test_web import submit

DETAIL = "SELECT password_hash FROM users WHERE email='ana@example.com'\n/srv/secret.py"


@pytest.fixture
def broken(monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError(DETAIL)

    monkeypatch.setattr(TicketService, "search", explode)


def test_api_errors_are_generic_and_detailed_only_in_the_log(client, broken, caplog):
    headers = headers_for(client, ACME_ADMIN)
    caplog.set_level(logging.INFO, logger="ticketflow")

    response = client.get("/api/v1/tickets", headers=headers)

    request_id = response.headers["X-Request-ID"]
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Se ha producido un error interno.",
        "request_id": request_id,
    }
    entry = next(
        json.loads(r.getMessage())
        for r in caplog.records
        if "unhandled_error" in r.getMessage()
    )
    assert entry["request_id"] == request_id
    assert entry["error"]["type"] == "RuntimeError" and entry["error"]["frames"]
    assert "SELECT password_hash" in entry["error"]["message"]
    assert "ana@example.com" not in entry["error"]["message"]
    assert "\n" not in entry["error"]["message"]


def test_panel_errors_are_generic(client, broken):
    submit(client, "/app/login", email=ACME_ADMIN, password=SEED_PASSWORD)

    response = client.get("/app/tickets")

    assert response.status_code == 500
    assert "Se ha producido un error interno." in response.text
    for leak in ("SELECT", "RuntimeError", "Traceback", "secret.py"):
        assert leak not in response.text


def test_database_failures_do_not_reach_the_client(client, monkeypatch):
    from sqlalchemy import text

    def broken_query(self, *_args, **_kwargs):
        self._session.execute(text("SELECT * FROM tabla_que_no_existe"))

    monkeypatch.setattr(AuthService, "login", broken_query)

    response = client.post(
        "/api/v1/auth/login", json={"email": ACME_ADMIN, "password": "x"}
    )

    assert response.status_code == 500
    assert "tabla" not in response.text and "sqlite" not in response.text.lower()
    # The connection was released: the application keeps working.
    assert client.get("/app/login").status_code == 200


def assert_secure(response):
    headers = response.headers
    assert headers["X-Content-Type-Options"] == "nosniff", response.url
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Strict-Transport-Security"] == "max-age=31536000"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert headers["Permissions-Policy"]


@pytest.mark.parametrize(
    "method,url,status",
    [
        ("get", "/app/login", 200),
        ("get", "/app", 303),
        ("get", "/app/static/app.css", 200),
        ("get", "/api/v1/auth/me", 401),
        ("post", "/api/v1/auth/login", 422),
        ("delete", "/api/v1/audit", 405),
        ("get", "/no-existe", 404),
        ("get", "/docs", 200),
        ("get", "/redoc", 200),
        ("get", "/openapi.json", 200),
    ],
)
def test_security_headers_on_every_kind_of_response(client, method, url, status):
    response = client.request(method, url, follow_redirects=False)

    assert response.status_code == status
    assert_secure(response)


def test_security_headers_on_downloads_and_failures(client, broken):
    headers = headers_for(client, ACME_CLIENT)
    register(client)

    assert_secure(client.get("/api/v1/exports/tickets", headers=headers))
    assert_secure(client.get("/api/v1/tickets", headers=headers))  # 500


def test_only_documentation_pages_may_load_external_code(client):
    api = client.get("/api/v1/auth/me").headers["Content-Security-Policy"]
    panel = client.get("/app/login").headers["Content-Security-Policy"]
    docs = client.get("/docs").headers["Content-Security-Policy"]

    assert api.startswith("default-src 'none'")
    assert "unsafe-inline" not in panel and "https:" not in panel
    assert "https://cdn.jsdelivr.net" in docs
