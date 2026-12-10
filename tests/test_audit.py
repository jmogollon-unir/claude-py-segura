import json

import pytest
from sqlalchemy import delete, text, update
from sqlalchemy.exc import IntegrityError

from app.models import AuditAction, AuditEntry
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    ELENA_ID,
    GLOBEX,
    GLOBEX_ADMIN,
    LUCIA_ID,
    MARCOS_ID,
    NEW_PASSWORD,
    PASSWORD,
    ROOT,
    SEED_PASSWORD,
    accept,
    bearer,
    confirm,
    headers_for,
    invitation_token,
    invite,
    login,
    register,
    request_code,
)

AUDIT = "/api/v1/audit"
TICKETS = "/api/v1/tickets"
MEMBER = f"/api/v1/organizations/{ACME}/users/{ELENA_ID}"


def entries(db_all, action=None):
    return [e for e in db_all(AuditEntry) if action is None or e.action == action]


def one(db_all, action):
    found = entries(db_all, action)
    assert len(found) == 1, found
    return found[0]


def test_sign_in_and_sign_out(client, db_all, clock):
    headers = headers_for(client, ACME_CLIENT)
    clock.advance(minutes=1)
    client.post("/api/v1/auth/logout", headers=headers)

    signed_in = one(db_all, AuditAction.LOGIN)
    signed_out = one(db_all, AuditAction.LOGOUT)

    assert (signed_in.actor_id, signed_in.organization_id) == (ELENA_ID, ACME)
    assert signed_in.changes == {"channel": "api"}
    assert signed_out.actor_id == ELENA_ID
    assert (signed_out.created_at - signed_in.created_at).seconds == 60


def test_failed_sign_ins_are_recorded_without_addresses(client, db_all):
    login(client, ACME_CLIENT, "Equivocada-Clave-1")
    login(client, "nadie@example.com", "Equivocada-Clave-1")

    known, unknown = entries(db_all, AuditAction.LOGIN_FAILED)

    assert (known.target_id, known.actor_id, unknown.target_id) == (ELENA_ID, None, None)
    assert "@" not in json.dumps([known.changes, unknown.changes])


def test_role_and_status_changes_keep_old_and_new_values(client, db_all):
    admin = headers_for(client, ACME_ADMIN)

    client.patch(f"{MEMBER}/role", headers=admin, json={"role": "agent"})
    client.patch(f"{MEMBER}/role", headers=admin, json={"role": "agent"})  # no change
    client.post(f"{MEMBER}/deactivate", headers=admin)
    client.post(f"{MEMBER}/reactivate", headers=admin)

    role = one(db_all, AuditAction.ROLE_CHANGED)
    assert (role.actor_id, role.target_id) == (LUCIA_ID, ELENA_ID)
    assert role.changes == {"role": ["client", "agent"]}
    assert one(db_all, AuditAction.USER_DEACTIVATED).target_id == ELENA_ID
    assert one(db_all, AuditAction.USER_REACTIVATED).target_id == ELENA_ID


def test_ticket_life_is_recorded(client, db_all):
    admin = headers_for(client, ACME_ADMIN)
    body = {"title": "Sin red", "description": "Nada", "category": "red"}

    ticket = client.post(TICKETS, headers=admin, json=body).json()["id"]
    client.patch(f"{TICKETS}/{ticket}", headers=admin, json={"title": "Sin wifi"})
    client.patch(f"{TICKETS}/{ticket}", headers=admin, json={"title": "Sin wifi"})
    client.put(f"{TICKETS}/{ticket}/status", headers=admin, json={"status": "on_hold"})
    client.put(
        f"{TICKETS}/{ticket}/assignee", headers=admin, json={"assignee_id": MARCOS_ID}
    )
    client.delete(f"{TICKETS}/{ticket}", headers=admin)

    trail = [e for e in entries(db_all) if e.target_type == "ticket"]
    assert [e.action for e in trail] == [
        AuditAction.TICKET_CREATED,
        AuditAction.TICKET_UPDATED,
        AuditAction.TICKET_STATUS_CHANGED,
        AuditAction.TICKET_ASSIGNED,
        AuditAction.TICKET_DELETED,
    ]
    assert {(e.actor_id, e.target_id, e.organization_id) for e in trail} == {
        (LUCIA_ID, ticket, ACME)
    }
    assert trail[1].changes == {"title": ["Sin red", "Sin wifi"]}
    assert trail[2].changes == {"status": ["open", "on_hold"]}
    assert trail[3].changes == {"assignee_id": [None, MARCOS_ID]}
    assert trail[4].changes["title"] == "Sin wifi"  # survives the deletion


def test_exports_are_recorded_only_when_a_file_is_produced(client, db_all):
    admin = headers_for(client, ACME_ADMIN)

    client.get("/api/v1/exports/tickets", headers=admin, params={"status": "open"})
    client.get("/api/v1/reports/monthly/export?month=2026-11&format=pdf", headers=admin)
    client.get("/api/v1/exports/tickets?filename=../x", headers=admin)

    tickets = one(db_all, AuditAction.TICKETS_EXPORTED)
    assert tickets.actor_id == LUCIA_ID
    assert tickets.changes == {
        "filename": "tickets-20261209.csv",
        "rows": 1,
        "filters": {"status": "open"},
    }
    assert one(db_all, AuditAction.REPORT_EXPORTED).changes["filters"] == {
        "month": "2026-11"
    }


def test_accounts_invitations_and_organizations(client, mailbox, db_all):
    register(client)
    confirm(client, request_code(client, mailbox))
    admin = headers_for(client, ACME_ADMIN)
    client.patch("/api/v1/auth/me", headers=admin, json={"name": "Lucía M."})
    invite(client, admin)
    accept(client, invitation_token(mailbox))
    root = headers_for(client, ROOT)
    client.post(
        "/api/v1/organizations", headers=root, json={"slug": "initech", "name": "Initech"}
    )
    client.post(f"/api/v1/organizations/{GLOBEX}/deactivate", headers=root)

    recorded = {e.action for e in entries(db_all)}

    assert recorded >= {
        AuditAction.REGISTERED,
        AuditAction.PASSWORD_RESET,
        AuditAction.PROFILE_UPDATED,
        AuditAction.INVITATION_CREATED,
        AuditAction.INVITATION_ACCEPTED,
        AuditAction.ORGANIZATION_CREATED,
        AuditAction.ORGANIZATION_DEACTIVATED,
    }


def test_no_credentials_end_up_in_the_audit_log(client, mailbox, db_all):
    register(client)
    token = login(client).json()["access_token"]
    code = request_code(client, mailbox)
    confirm(client, code)
    invite(client, headers_for(client, ACME_ADMIN))
    invitation = invitation_token(mailbox)
    accept(client, invitation)

    dump = json.dumps([e.changes for e in entries(db_all)])

    for secret in (PASSWORD, NEW_PASSWORD, SEED_PASSWORD, token, code, invitation):
        assert secret not in dump


def test_rejected_operations_leave_no_trace(client, db_all):
    admin = headers_for(client, ACME_ADMIN)

    client.patch(f"{MEMBER}/role", headers=admin, json={"role": "global_admin"})
    client.delete(f"{TICKETS}/6", headers=admin)

    assert [e.action for e in entries(db_all)] == [AuditAction.LOGIN]


@pytest.mark.parametrize(
    "statement",
    [
        update(AuditEntry).values(actor_id=None),
        delete(AuditEntry),
        text("UPDATE audit_entries SET changes = '{}'"),
        text("DELETE FROM audit_entries"),
    ],
)
def test_the_database_refuses_to_rewrite_the_log(app, client, db_all, statement):
    headers_for(client, ACME_ADMIN)
    before = [(e.id, e.actor_id, e.changes) for e in entries(db_all)]

    with app.state.session_factory() as session, pytest.raises(IntegrityError):
        session.execute(statement)

    assert [(e.id, e.actor_id, e.changes) for e in entries(db_all)] == before


def test_no_route_modifies_the_audit_log(app, client):
    paths = app.openapi()["paths"]
    audit_routes = {path: set(ops) for path, ops in paths.items() if "audit" in path}
    assert audit_routes == {AUDIT: {"get"}}

    root = headers_for(client, ROOT)
    for method in ("post", "put", "patch", "delete"):
        assert client.request(method, AUDIT, headers=root).status_code == 405
        assert client.request(method, f"{AUDIT}/1", headers=root).status_code == 404


def test_each_administrator_sees_their_scope(client):
    acme = headers_for(client, ACME_ADMIN)
    headers_for(client, GLOBEX_ADMIN)
    root = headers_for(client, ROOT)

    def organizations(headers, **params):
        page = client.get(AUDIT, headers=headers, params=params).json()
        return {item["organization_id"] for item in page["items"]}

    assert organizations(acme) == {ACME}
    assert organizations(acme, organization_id=GLOBEX) == set()
    assert organizations(root) == {ACME, GLOBEX, None}


@pytest.mark.parametrize("email", [ACME_AGENT, ACME_CLIENT])
def test_only_administrators_can_read_it(client, email):
    assert client.get(AUDIT, headers=headers_for(client, email)).status_code == 403


def test_filters_and_pagination(client, clock):
    headers_for(client, ACME_ADMIN)
    clock.advance(days=1)  # tokens expire, so the administrator signs in again
    for _ in range(3):
        headers_for(client, ACME_CLIENT)
    admin = headers_for(client, ACME_ADMIN)

    page = client.get(
        AUDIT, headers=admin, params={"actor_id": ELENA_ID, "page_size": 2}
    ).json()
    dated = client.get(AUDIT, headers=admin, params={"created_to": "2026-12-09"}).json()

    assert (page["total"], page["pages"], len(page["items"])) == (3, 2, 2)
    assert page["items"][0]["id"] > page["items"][1]["id"]
    assert [i["actor_id"] for i in dated["items"]] == [LUCIA_ID]
    for bad in ("page_size=101", "action=nada", "sort=id"):
        assert client.get(f"{AUDIT}?{bad}", headers=admin).status_code == 422
    assert client.get(AUDIT, headers=bearer("x")).status_code == 401
