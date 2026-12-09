import pytest

from app.models import Organization
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_CLIENT,
    GLOBEX_ADMIN,
    ROOT,
    accept,
    headers_for,
    invitation_token,
    invite,
    login,
    SEED_PASSWORD,
)


def test_global_admin_creates_reads_and_lists(client):
    root = headers_for(client, ROOT)

    created = client.post(
        "/api/v1/organizations", headers=root, json={"slug": "Initech", "name": "Initech"}
    ).json()

    assert created == {"id": 3, "slug": "initech", "name": "Initech", "is_active": True}
    assert client.get("/api/v1/organizations/3", headers=root).json() == created
    listed = client.get("/api/v1/organizations", headers=root).json()
    assert [o["slug"] for o in listed] == ["acme", "globex", "initech"]


@pytest.mark.parametrize(
    "body,status",
    [
        ({"slug": "acme", "name": "Otra"}, 409),
        ({"slug": "con espacios", "name": "X"}, 422),
        ({"slug": "ok", "name": "X", "is_active": False}, 422),
        ({"slug": "ok", "name": "X", "id": 99}, 422),
    ],
)
def test_invalid_organizations_are_rejected(client, db_all, body, status):
    response = client.post(
        "/api/v1/organizations", headers=headers_for(client, ROOT), json=body
    )

    assert response.status_code == status
    assert len(db_all(Organization)) == 2


@pytest.mark.parametrize("identifier,status", [("999", 404), ("0", 422), ("9" * 30, 422)])
def test_missing_or_absurd_identifiers(client, identifier, status):
    root = headers_for(client, ROOT)

    assert client.get(f"/api/v1/organizations/{identifier}", headers=root).status_code == status


def test_deactivation_shuts_the_organization_out(client, mailbox):
    root = headers_for(client, ROOT)
    admin = headers_for(client, ACME_ADMIN)
    member = headers_for(client, ACME_CLIENT)
    invite(client, admin)
    token = invitation_token(mailbox)

    response = client.post(f"/api/v1/organizations/{ACME}/deactivate", headers=root)

    assert response.json()["is_active"] is False
    for headers in (admin, member):
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert login(client, ACME_CLIENT, SEED_PASSWORD).json() == {
        "detail": "Correo o contraseña incorrectos."
    }
    client.post("/api/v1/auth/password-recovery", json={"email": ACME_CLIENT})
    assert mailbox.messages_to(ACME_CLIENT) == []
    assert accept(client, token).status_code == 400
    assert invite(client, root, email="otra@example.com").status_code == 409
    assert headers_for(client, GLOBEX_ADMIN)  # other organizations are unaffected
