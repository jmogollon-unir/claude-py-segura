"""Journeys that cross the five modules, where one module relies on another."""

from tests.conftest import (
    ACME,
    ACME_ADMIN,
    GLOBEX,
    NURIA_ID,
    PASSWORD,
    ROOT,
    SEED_PASSWORD,
    accept,
    headers_for,
    invitation_token,
    invite,
)
from tests.test_exports import read_csv
from tests.test_web import csrf_from, submit

AGENT = "agente.nuevo@example.com"
TICKETS = "/api/v1/tickets"


def test_from_invitation_to_audit_through_the_api(client, mailbox):
    root = headers_for(client, ROOT)
    organization = client.post(
        "/api/v1/organizations", headers=root, json={"slug": "initech", "name": "Initech"}
    ).json()["id"]
    people = {}
    for email, role in ((AGENT, "agent"), ("cliente@example.com", "client")):
        invite(client, root, email=email, role=role, organization=organization)
        token = invitation_token(mailbox, email)
        people[role] = accept(client, token).json()["id"]
    customer = headers_for(client, "cliente@example.com", PASSWORD)
    agent = headers_for(client, AGENT, PASSWORD)

    ticket = client.post(
        TICKETS,
        headers=customer,
        json={"title": "Sin acceso", "description": "Nada", "category": "red"},
    ).json()["id"]
    client.put(
        f"{TICKETS}/{ticket}/assignee", headers=root, json={"assignee_id": people["agent"]}
    )
    client.put(f"{TICKETS}/{ticket}/status", headers=agent, json={"status": "closed"})

    kinds = [
        n["kind"]
        for headers in (agent, customer)
        for n in client.get("/api/v1/notifications", headers=headers).json()["items"]
    ]
    assert kinds == ["ticket_assigned", "ticket_status_changed"]
    exported = client.get("/api/v1/exports/tickets", headers=customer).content
    assert [(r["N.º"], r["Estado"]) for r in read_csv(exported)] == [(str(ticket), "Cerrado")]
    report = client.get("/api/v1/reports/monthly?month=2026-12", headers=agent).json()
    assert (report["total_opened"], report["total_closed"]) == (1, 1)

    trail = client.get(
        f"/api/v1/audit?organization_id={organization}&page_size=100", headers=root
    ).json()["items"]
    assert {e["action"] for e in trail} >= {
        "organization.created",
        "invitation.created",
        "invitation.accepted",
        "auth.login",
        "ticket.created",
        "ticket.assigned",
        "ticket.status_changed",
        "export.tickets",
    }

    client.post(f"/api/v1/organizations/{organization}/deactivate", headers=root)
    for headers in (customer, agent):
        assert client.get(TICKETS, headers=headers).status_code == 401


def test_the_panel_links_every_module(client, mailbox):
    assert submit(
        client, "/app/login", email=ACME_ADMIN, password=SEED_PASSWORD
    ).is_redirect
    home = client.get("/app")
    for path in ("/app/tickets", "/app/export", "/app/users", "/app/audit"):
        assert f'href="{path}"' in home.text
        assert client.get(path).status_code == 200

    token = csrf_from(home)
    client.post(
        f"/app/organizations/{ACME}/invitations",
        data={"csrf_token": token, "email": AGENT, "role": "agent"},
    )
    client.post(
        "/app/tickets/new",
        data={
            "csrf_token": token,
            "title": "Desde el panel",
            "description": "Detalle",
            "priority": "high",
            "category": "red",
        },
    )
    download = client.post(
        "/app/export/tickets", data={"csrf_token": token, "q": "desde el panel"}
    )

    assert invitation_token(mailbox, AGENT)
    assert [row["Título"] for row in read_csv(download.content)] == ["Desde el panel"]
    audit = client.get("/app/audit").text
    for action in ("invitation.created", "ticket.created", "export.tickets"):
        assert f"<td>{action}</td>" in audit


def test_agents_of_a_deactivated_organization_cannot_be_assigned(client):
    root = headers_for(client, ROOT)
    client.post(f"/api/v1/organizations/{GLOBEX}/deactivate", headers=root)

    response = client.put(
        f"{TICKETS}/7/assignee", headers=root, json={"assignee_id": NURIA_ID}
    )

    assert response.status_code == 422
    submit(client, "/app/login", email=ROOT, password=SEED_PASSWORD)
    page = client.get("/app/tickets").text
    assert "Marcos Vidal</option>" in page and "Nuria Campos</option>" not in page
