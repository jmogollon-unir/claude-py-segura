import pytest

from app.models import Role, User
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_CLIENT,
    DIEGO_ID,
    ELENA_ID,
    GLOBEX,
    GLOBEX_ADMIN,
    LUCIA_ID,
    ROOT,
    ROOT_ID,
    SEED_PASSWORD,
    headers_for,
    login,
)

MEMBERS = f"/api/v1/organizations/{ACME}/users"


def user(db_all, user_id) -> User:
    return next(row for row in db_all(User) if row.id == user_id)


def snapshot(db_all):
    return [
        (u.id, u.email, u.name, u.role, u.organization_id, u.is_active, u.password_hash)
        for u in db_all(User)
    ]


def test_list_contains_only_that_organization(client):
    members = client.get(MEMBERS, headers=headers_for(client, ACME_ADMIN)).json()

    assert {m["email"] for m in members} == {
        "lucia@acme.example.com",
        "marcos@acme.example.com",
        "elena@acme.example.com",
    }
    assert all(m["organization_id"] == ACME and "password_hash" not in m for m in members)


def test_global_admin_manages_any_organization(client):
    root = headers_for(client, ROOT)

    response = client.patch(
        f"/api/v1/organizations/{GLOBEX}/users/{DIEGO_ID}/role",
        headers=root,
        json={"role": "org_admin"},
    )

    assert response.json()["role"] == "org_admin"


def test_role_change_applies_to_the_open_session(client):
    admin = headers_for(client, ACME_ADMIN)
    member = headers_for(client, ACME_CLIENT)
    assert client.get(MEMBERS, headers=member).status_code == 403

    client.patch(f"{MEMBERS}/{ELENA_ID}/role", headers=admin, json={"role": "org_admin"})

    assert client.get(MEMBERS, headers=member).status_code == 200


def test_deactivated_user_cannot_sign_in_until_reactivated(client, mailbox):
    admin = headers_for(client, ACME_ADMIN)
    member = headers_for(client, ACME_CLIENT)

    off = client.post(f"{MEMBERS}/{ELENA_ID}/deactivate", headers=admin)

    assert off.json()["is_active"] is False
    assert client.get("/api/v1/auth/me", headers=member).status_code == 401
    assert login(client, ACME_CLIENT, SEED_PASSWORD).status_code == 401
    client.post("/api/v1/auth/password-recovery", json={"email": ACME_CLIENT})
    assert mailbox.messages_to(ACME_CLIENT) == []

    on = client.post(f"{MEMBERS}/{ELENA_ID}/reactivate", headers=admin)

    assert on.json()["is_active"] is True
    assert client.get("/api/v1/auth/me", headers=member).status_code == 401  # stays closed
    assert login(client, ACME_CLIENT, SEED_PASSWORD).status_code == 200


@pytest.mark.parametrize("target", [DIEGO_ID, ROOT_ID, 999])
def test_users_outside_the_organization_are_not_found(client, db_all, target):
    admin = headers_for(client, ACME_ADMIN)
    before = snapshot(db_all)

    responses = [
        client.patch(f"{MEMBERS}/{target}/role", headers=admin, json={"role": "client"}),
        client.post(f"{MEMBERS}/{target}/deactivate", headers=admin),
        client.post(f"{MEMBERS}/{target}/reactivate", headers=admin),
    ]

    assert [r.status_code for r in responses] == [404] * 3
    assert snapshot(db_all) == before


def test_another_organization_cannot_be_reached_by_its_path(client, db_all):
    admin = headers_for(client, ACME_ADMIN)
    before = snapshot(db_all)

    response = client.post(
        f"/api/v1/organizations/{GLOBEX}/users/{DIEGO_ID}/deactivate", headers=admin
    )

    assert response.status_code == 404
    assert snapshot(db_all) == before


def test_org_admin_cannot_grant_the_global_role(client, db_all):
    admin = headers_for(client, ACME_ADMIN)

    for target in (LUCIA_ID, ELENA_ID):
        response = client.patch(
            f"{MEMBERS}/{target}/role", headers=admin, json={"role": "global_admin"}
        )
        assert response.status_code == 422

    assert [u.id for u in db_all(User) if u.role is Role.GLOBAL_ADMIN] == [ROOT_ID]


def test_nobody_changes_their_own_role_or_status(client, db_all):
    admin = headers_for(client, ACME_ADMIN)
    before = snapshot(db_all)

    demote = client.patch(
        f"{MEMBERS}/{LUCIA_ID}/role", headers=admin, json={"role": "client"}
    )
    disable = client.post(f"{MEMBERS}/{LUCIA_ID}/deactivate", headers=admin)

    assert (demote.status_code, disable.status_code) == (403, 403)
    assert snapshot(db_all) == before


@pytest.mark.parametrize(
    "extra",
    [
        {"organization_id": GLOBEX},
        {"is_active": False},
        {"email": "robado@example.com"},
        {"password_hash": "x"},
        {"id": ROOT_ID},
    ],
)
def test_role_change_accepts_nothing_but_the_role(client, db_all, extra):
    admin = headers_for(client, ACME_ADMIN)
    before = snapshot(db_all)

    response = client.patch(
        f"{MEMBERS}/{ELENA_ID}/role", headers=admin, json={"role": "agent", **extra}
    )

    assert response.status_code == 422
    assert snapshot(db_all) == before


def test_profile_update_changes_the_name(client, db_all):
    me = headers_for(client, ACME_CLIENT)

    response = client.patch("/api/v1/auth/me", headers=me, json={"name": "Elena R."})

    assert response.json()["name"] == "Elena R."
    assert user(db_all, ELENA_ID).role is Role.CLIENT


@pytest.mark.parametrize(
    "extra",
    [
        {"role": "global_admin"},
        {"organization_id": GLOBEX},
        {"is_active": False},
        {"email": "otro@example.com"},
    ],
)
def test_profile_update_rejects_protected_fields(client, db_all, extra):
    me = headers_for(client, ACME_CLIENT)
    before = snapshot(db_all)

    response = client.patch("/api/v1/auth/me", headers=me, json={"name": "Elena", **extra})

    assert response.status_code == 422
    assert snapshot(db_all) == before


def test_globex_admin_sees_nothing_of_acme(client):
    headers = headers_for(client, GLOBEX_ADMIN)

    response = client.get(MEMBERS, headers=headers)

    assert (response.status_code, response.json()) == (404, {"detail": "No encontrado."})
