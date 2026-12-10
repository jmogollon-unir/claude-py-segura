import pytest

from app.models import Ticket, TicketTag
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    ELENA_ID,
    MARCOS_ID,
    ROOT,
    headers_for,
)

TICKETS = "/api/v1/tickets"
VALID = {"title": "Sin red", "description": "No hay conexión.", "category": "Red"}


def test_full_lifecycle(client, clock, db_all):
    owner = headers_for(client, ACME_CLIENT)
    created = client.post(
        TICKETS,
        headers=owner,
        json={**VALID, "priority": "high", "tags": ["Wifi", "wifi", "oficina"]},
    )

    assert created.status_code == 201
    ticket = created.json()
    assert ticket == {
        "id": 9,
        "organization_id": ACME,
        "title": "Sin red",
        "description": "No hay conexión.",
        "priority": "high",
        "status": "open",
        "category": "red",
        "tags": ["oficina", "wifi"],
        "creator_id": ELENA_ID,
        "assignee_id": None,
        "created_at": "2026-12-09T12:00:00Z",
        "updated_at": "2026-12-09T12:00:00Z",
    }

    clock.advance(minutes=5)
    agent = headers_for(client, ACME_AGENT)
    client.put(f"{TICKETS}/9/assignee", headers=agent, json={"assignee_id": MARCOS_ID})
    client.put(f"{TICKETS}/9/status", headers=agent, json={"status": "in_progress"})
    client.patch(f"{TICKETS}/9", headers=agent, json={"tags": ["wifi", "router"]})
    current = client.get(f"{TICKETS}/9", headers=owner).json()

    assert (current["assignee_id"], current["status"]) == (MARCOS_ID, "in_progress")
    assert current["tags"] == ["router", "wifi"]
    assert current["updated_at"] == "2026-12-09T12:05:00Z"
    assert current["created_at"] == ticket["created_at"]

    admin = headers_for(client, ACME_ADMIN)
    assert client.delete(f"{TICKETS}/9", headers=admin).status_code == 204
    assert client.get(f"{TICKETS}/9", headers=admin).status_code == 404
    assert not [t for t in db_all(TicketTag) if t.ticket_id == 9]


def test_count_by_status_includes_empty_states(client):
    response = client.get(f"{TICKETS}/count-by-status", headers=headers_for(client, ACME_ADMIN))

    assert response.json() == {
        "counts": {"open": 1, "in_progress": 1, "on_hold": 1, "resolved": 1, "closed": 1},
        "total": 5,
    }


def test_global_admin_must_name_an_organization(client):
    root = headers_for(client, ROOT)

    assert client.post(TICKETS, headers=root, json=VALID).status_code == 422
    missing = client.post(TICKETS, headers=root, json={**VALID, "organization_id": 99})
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
        {"title": "dos\nlíneas"},
        {"title": 123},
        {"description": ""},
        {"description": "x" * 10_001},
        {"description": "nulo\u0000"},
        {"priority": "critical"},
        {"category": ""},
        {"category": "x" * 51},
        {"tags": "red"},
        {"tags": ["con espacio"]},
        {"tags": ["x" * 31]},
        {"tags": [f"t{n}" for n in range(11)]},
        {"organization_id": "1"},
        {"organization_id": 0},
    ],
)
def test_invalid_fields_are_rejected(client, db_all, change):
    headers = headers_for(client, ACME_CLIENT)

    response = client.post(TICKETS, headers=headers, json={**VALID, **change})

    assert response.status_code == 422
    assert len(db_all(Ticket)) == 8


def test_unpaired_surrogates_are_rejected(client):
    headers = {**headers_for(client, ACME_CLIENT), "Content-Type": "application/json"}
    body = '{"title": "\\ud800", "description": "x", "category": "red"}'

    assert client.post(TICKETS, headers=headers, content=body).status_code == 422


def test_limits_are_inclusive_and_line_breaks_are_kept(client):
    headers = headers_for(client, ACME_CLIENT)
    body = {"title": "t" * 200, "description": "uno\r\ndos\ttres", "category": "c" * 50}

    response = client.post(TICKETS, headers=headers, json=body)

    assert response.status_code == 201
    assert response.json()["description"] == "uno\ndos\ttres"


@pytest.mark.parametrize(
    "path,method,body",
    [
        ("/1", "patch", {}),
        ("/1", "patch", {"title": None}),
        ("/1/status", "put", {"status": "pending"}),
        ("/1/status", "put", {}),
        ("/1/assignee", "put", {}),
        ("/1/assignee", "put", {"assignee_id": "3"}),
        ("/1/assignee", "put", {"assignee_id": True}),
    ],
)
def test_invalid_changes_are_rejected(client, path, method, body):
    headers = headers_for(client, ACME_ADMIN)

    response = client.request(method, TICKETS + path, headers=headers, json=body)

    assert response.status_code == 422


@pytest.mark.parametrize("identifier", ["0", "-1", "abc", "9" * 30])
def test_absurd_identifiers_are_rejected(client, identifier):
    headers = headers_for(client, ACME_ADMIN)

    assert client.get(f"{TICKETS}/{identifier}", headers=headers).status_code == 422
