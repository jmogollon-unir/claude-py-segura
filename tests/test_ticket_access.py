import pytest
from sqlalchemy import update

from app.models import Role, Ticket, User
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    GLOBEX,
    GLOBEX_ADMIN,
    GLOBEX_CLIENT,
    MARCOS_ID,
    NURIA_ID,
    PASSWORD,
    ROOT,
    headers_for,
    register,
)

OTHER_CLIENT = "otro.cliente@example.com"  # client of the same organization
OUTSIDER = "libre@example.com"  # self-registered, no organization
ACTORS = [
    None, ROOT, ACME_ADMIN, GLOBEX_ADMIN, ACME_AGENT, ACME_CLIENT, OTHER_CLIENT, OUTSIDER
]

TICKETS = "/api/v1/tickets"
ONE = TICKETS + "/{ticket_id}"
NEW = {"title": "Nuevo", "description": "Detalle", "category": "red", "organization_id": ACME}

SEES = [401, 200, 200, 404, 200, 200, 404, 404]
STAFF = [401, 200, 200, 404, 200, 404, 404, 404]
SIGNED_IN = [401, 200, 200, 200, 200, 200, 200, 200]

# Ticket 1 belongs to Acme and was created by ACME_CLIENT.
MATRIX = {
    ("post", TICKETS): (NEW, [401, 201, 201, 404, 201, 201, 201, 404]),
    ("get", TICKETS): (None, SIGNED_IN),
    ("get", TICKETS + "/count-by-status"): (None, SIGNED_IN),
    ("get", ONE): (None, SEES),
    ("patch", ONE): ({"title": "Cambiado"}, SEES),
    ("put", ONE + "/status"): ({"status": "closed"}, STAFF),
    ("put", ONE + "/assignee"): ({"assignee_id": None}, STAFF),
    ("delete", ONE): (None, [401, 204, 204, 404, 404, 404, 404, 404]),
}
TICKET_ENDPOINTS = set(MATRIX)


def act_as(app, client, actor):
    if actor is None:
        return {}
    if actor not in (OTHER_CLIENT, OUTSIDER):
        return headers_for(client, actor)
    register(client, email=actor, name="Sin Equipo")
    if actor == OTHER_CLIENT:
        with app.state.session_factory() as session:
            session.execute(
                update(User).where(User.email == actor).values(organization_id=ACME)
            )
            session.commit()
    return headers_for(client, actor, PASSWORD)


def snapshot(db_all):
    return [
        (t.id, t.title, t.status, t.assignee_id, t.organization_id, t.creator_id)
        for t in db_all(Ticket)
    ]


@pytest.mark.parametrize("actor", ACTORS, ids=lambda a: (a or "anonymous").split("@")[0])
@pytest.mark.parametrize("method,path", list(MATRIX), ids=lambda v: v.replace("/", "_"))
def test_access_matrix(app, client, db_all, method, path, actor):
    body, expected = MATRIX[(method, path)]
    headers = act_as(app, client, actor)
    before = snapshot(db_all)

    response = client.request(
        method, path.format(ticket_id=1), headers=headers, json=body
    )

    assert response.status_code == expected[ACTORS.index(actor)], response.text
    if response.status_code >= 400:
        assert snapshot(db_all) == before


@pytest.mark.parametrize(
    "actor,visible",
    [
        (ROOT, {1, 2, 3, 4, 5, 6, 7, 8}),
        (ACME_ADMIN, {1, 2, 3, 4, 5}),
        (ACME_AGENT, {1, 2, 3, 4, 5}),
        (ACME_CLIENT, {1, 2, 4}),
        (GLOBEX_CLIENT, {6, 7}),
        (OTHER_CLIENT, set()),
        (OUTSIDER, set()),
    ],
)
def test_lists_and_counts_only_cover_visible_tickets(app, client, actor, visible):
    headers = act_as(app, client, actor)

    listed = client.get(TICKETS, headers=headers).json()
    counted = client.get(TICKETS + "/count-by-status", headers=headers).json()

    assert {item["id"] for item in listed["items"]} == visible
    assert listed["total"] == counted["total"] == len(visible)


@pytest.mark.parametrize("filters", ["organization_id=2", "q=facturación", "assignee_id=6"])
def test_filters_cannot_widen_the_scope(client, filters):
    headers = headers_for(client, ACME_ADMIN)

    assert client.get(f"{TICKETS}?{filters}", headers=headers).json()["items"] == []


def test_foreign_and_missing_tickets_look_the_same(client):
    headers = headers_for(client, ACME_AGENT)

    foreign = client.get(f"{TICKETS}/6", headers=headers)
    missing = client.get(f"{TICKETS}/999", headers=headers)

    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())
    assert foreign.status_code == 404


@pytest.mark.parametrize(
    "extra",
    [
        {"organization_id": GLOBEX},
        {"creator_id": 1},
        {"status": "closed"},
        {"assignee_id": MARCOS_ID},
        {"created_at": "2020-01-01T00:00:00Z"},
        {"id": 99},
    ],
)
def test_update_accepts_only_whitelisted_fields(client, db_all, extra):
    headers = headers_for(client, ACME_CLIENT)
    before = snapshot(db_all)

    response = client.patch(f"{TICKETS}/1", headers=headers, json={"title": "X", **extra})

    assert response.status_code == 422
    assert snapshot(db_all) == before


@pytest.mark.parametrize("extra", [{"creator_id": 1}, {"status": "closed"}, {"assignee_id": 3}])
def test_creation_ignores_no_protected_field(client, db_all, extra):
    headers = headers_for(client, ACME_CLIENT)

    response = client.post(TICKETS, headers=headers, json={**NEW, **extra})

    assert response.status_code == 422
    assert len(db_all(Ticket)) == 8


@pytest.mark.parametrize("assignee", [NURIA_ID, 2, 4, 1, 999])
def test_only_active_agents_of_the_organization_can_be_assigned(client, db_all, assignee):
    headers = headers_for(client, ACME_ADMIN)
    before = snapshot(db_all)

    response = client.put(
        f"{TICKETS}/3/assignee", headers=headers, json={"assignee_id": assignee}
    )

    assert (response.status_code, response.json()) == (
        422,
        {"detail": "El agente indicado no es válido."},
    )
    assert snapshot(db_all) == before


@pytest.mark.parametrize("action", ["deactivate", "demote"])
def test_agents_release_pending_tickets_when_they_leave(client, db_all, action):
    headers = headers_for(client, ACME_ADMIN)
    member = f"/api/v1/organizations/{ACME}/users/{MARCOS_ID}"

    if action == "deactivate":
        client.post(f"{member}/deactivate", headers=headers)
    else:
        client.patch(f"{member}/role", headers=headers, json={"role": Role.CLIENT})

    assignees = {t.id: t.assignee_id for t in db_all(Ticket)}
    assert assignees[1] is None and assignees[2] is None
    assert assignees[4] == MARCOS_ID  # resolved tickets keep their history
    refused = client.put(
        f"{TICKETS}/1/assignee", headers=headers, json={"assignee_id": MARCOS_ID}
    )
    assert refused.status_code == 422
