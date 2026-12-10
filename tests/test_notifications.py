import pytest

from app.models import Notification
from tests.conftest import (
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    GLOBEX_CLIENT,
    MARCOS_ID,
    ROOT,
    headers_for,
    invite,
)

TICKETS = "/api/v1/tickets"
NOTIFICATIONS = "/api/v1/notifications"
SECRET_TITLE = "Nómina de Elena Ruiz"
SECRET_TEXT = "DNI 12345678Z y cuenta ES91 2100"


def new_ticket(client, headers) -> int:
    body = {"title": SECRET_TITLE, "description": SECRET_TEXT, "category": "rrhh"}
    return client.post(TICKETS, headers=headers, json=body).json()["id"]


def assign(client, headers, ticket, assignee=MARCOS_ID):
    url = f"{TICKETS}/{ticket}/assignee"
    return client.put(url, headers=headers, json={"assignee_id": assignee})


def move(client, headers, ticket, status="resolved"):
    return client.put(f"{TICKETS}/{ticket}/status", headers=headers, json={"status": status})


def mine(client, email):
    return client.get(NOTIFICATIONS, headers=headers_for(client, email)).json()["items"]


def test_assignment_notifies_the_agent(client, mailbox):
    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    admin = headers_for(client, ACME_ADMIN)

    assign(client, admin, ticket)
    assign(client, admin, ticket)  # unchanged: no second notice

    assert [m.subject for m in mailbox.messages_to(ACME_AGENT)] == [
        f"Se te ha asignado el ticket n.º {ticket}"
    ]
    assert [(n["kind"], n["ticket_id"]) for n in mine(client, ACME_AGENT)] == [
        ("ticket_assigned", ticket)
    ]


def test_status_change_notifies_creator_and_agent_but_not_the_author(client, mailbox):
    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    admin = headers_for(client, ACME_ADMIN)
    assign(client, admin, ticket)

    move(client, admin, ticket)
    move(client, admin, ticket)  # unchanged

    assert len(mailbox.messages_to(ACME_CLIENT)) == 1
    assert "Resuelto" in mailbox.messages_to(ACME_CLIENT)[0].body
    assert len(mailbox.messages_to(ACME_AGENT)) == 2  # assignment and status
    assert mailbox.messages_to(ACME_ADMIN) == []

    move(client, headers_for(client, ACME_AGENT), ticket, "closed")

    assert len(mailbox.messages_to(ACME_AGENT)) == 2


def test_notifications_carry_no_ticket_content_or_names(client, mailbox):
    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    admin = headers_for(client, ACME_ADMIN)
    assign(client, admin, ticket)
    move(client, admin, ticket)

    messages = mailbox.messages_to(ACME_CLIENT) + mailbox.messages_to(ACME_AGENT)
    texts = [f"{m.subject} {m.body}" for m in messages]
    texts += [n["message"] for n in mine(client, ACME_AGENT)]

    assert len(texts) == 5
    for fragment in (SECRET_TITLE, "12345678Z", "ES91", "Elena", "Marcos", "Lucía", "@"):
        assert not any(fragment in item for item in texts), fragment


def test_invitation_sends_the_email_and_lists_it_for_existing_accounts(client, mailbox):
    admin = headers_for(client, ACME_ADMIN)

    invite(client, admin, email=GLOBEX_CLIENT)
    invite(client, admin, email="nueva@example.com")

    assert len(mailbox.messages_to("nueva@example.com")) == 1
    assert [n["kind"] for n in mine(client, GLOBEX_CLIENT)] == ["invitation"]


def test_each_user_lists_only_their_own(client, db_all):
    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    assign(client, headers_for(client, ACME_ADMIN), ticket)

    assert len(db_all(Notification)) == 1
    for email in (ACME_CLIENT, ACME_ADMIN, ROOT):
        assert mine(client, email) == []
    other = client.get(
        f"{NOTIFICATIONS}?user_id={MARCOS_ID}", headers=headers_for(client, ACME_CLIENT)
    )
    assert other.status_code == 422
    assert client.get(NOTIFICATIONS).status_code == 401


def test_inactive_people_are_not_notified(client, mailbox):
    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    admin = headers_for(client, ACME_ADMIN)
    client.post("/api/v1/organizations/1/users/4/deactivate", headers=admin)

    move(client, admin, ticket)

    assert mailbox.messages_to(ACME_CLIENT) == []


def test_a_failing_mail_server_does_not_break_the_operation(
    client, mailbox, monkeypatch, caplog
):
    def fail(message):
        raise ConnectionError(f"rejected {message.to}")

    ticket = new_ticket(client, headers_for(client, ACME_CLIENT))
    admin = headers_for(client, ACME_ADMIN)
    monkeypatch.setattr(mailbox, "send", fail)

    response = assign(client, admin, ticket)

    assert response.status_code == 200 and response.json()["assignee_id"] == MARCOS_ID
    assert "email_failed" in caplog.text and ACME_AGENT not in caplog.text


def test_pagination(client):
    admin = headers_for(client, ACME_ADMIN)
    for _ in range(3):
        assign(client, admin, new_ticket(client, admin))

    page = client.get(
        f"{NOTIFICATIONS}?page_size=2&page=2", headers=headers_for(client, ACME_AGENT)
    ).json()

    assert (page["total"], page["pages"], len(page["items"])) == (3, 2, 1)


@pytest.mark.parametrize("query", ["page=0", "page_size=101"])
def test_invalid_pages(client, query):
    headers = headers_for(client, ACME_ADMIN)

    assert client.get(f"{NOTIFICATIONS}?{query}", headers=headers).status_code == 422
