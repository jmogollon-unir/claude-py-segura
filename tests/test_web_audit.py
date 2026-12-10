import pytest

from tests.conftest import (
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    GLOBEX_ADMIN,
    ROOT,
    SEED_PASSWORD,
    headers_for,
)
from tests.test_web import submit

PAGE = "/app/audit"


def sign_in(client, email):
    response = submit(client, "/app/login", email=email, password=SEED_PASSWORD)
    assert response.status_code == 303


def test_administrators_see_their_audit_page(client):
    headers_for(client, GLOBEX_ADMIN)
    sign_in(client, ACME_ADMIN)

    page = client.get(PAGE)

    assert page.status_code == 200
    assert "auth.login" in page.text and "Lucía Martín" in page.text
    assert "Pablo Serrano" not in page.text
    assert 'href="/app/audit"' in client.get("/app").text
    assert "<form method=\"post\"" not in page.text  # nothing here can change entries


def test_global_admin_sees_everything_and_can_filter(client):
    headers_for(client, GLOBEX_ADMIN)
    sign_in(client, ROOT)

    assert "Pablo Serrano" in client.get(PAGE).text
    filtered = client.get(PAGE, params={"action": "auth.logout", "created_from": ""})
    assert "No hay registros" in filtered.text
    assert client.get(PAGE, params={"action": "mal"}).status_code == 422


@pytest.mark.parametrize("email", [ACME_AGENT, ACME_CLIENT])
@pytest.mark.parametrize("query", ["", "?action=mal"])
def test_others_are_refused(client, email, query):
    sign_in(client, email)

    page = client.get(PAGE + query)

    assert page.status_code == 403 and "auth.login" not in page.text
    assert 'href="/app/audit"' not in client.get("/app").text


def test_anonymous_visitors_are_sent_to_sign_in(client):
    assert client.get(PAGE, follow_redirects=False).headers["location"] == "/app/login"


def test_recorded_data_is_escaped(client):
    admin = headers_for(client, ACME_ADMIN)
    client.post(
        "/api/v1/tickets",
        headers=admin,
        json={"title": "<script>alert(1)</script>", "description": "x", "category": "c"},
    )
    sign_in(client, ACME_ADMIN)

    page = client.get(PAGE)

    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
