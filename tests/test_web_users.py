import pytest

from app.models import Invitation, User
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    GLOBEX,
    INVITEE,
    PASSWORD,
    ROOT,
    SEED_PASSWORD,
    accept,
    headers_for,
    invitation_token,
    invite,
)
from tests.test_web import csrf_from, submit

MEMBERS = f"/app/organizations/{ACME}/users"
INVITE = f"/app/organizations/{ACME}/invitations"


def sign_in(client, email):
    response = submit(client, "/app/login", email=email, password=SEED_PASSWORD)
    assert response.status_code == 303


def send_invitation(client, path=INVITE, **data):
    token = csrf_from(client.get("/app"))
    return client.post(path, data={"csrf_token": token, **data}, follow_redirects=False)


def test_org_admin_sees_their_members_and_the_form(client):
    sign_in(client, ACME_ADMIN)

    entry = client.get("/app/users", follow_redirects=False)
    page = client.get(MEMBERS)

    assert entry.headers["location"] == MEMBERS
    assert "marcos@acme.example.com" in page.text and "Agente de soporte" in page.text
    assert "globex" not in page.text
    assert f'action="{INVITE}"' in page.text and 'value="global_admin"' not in page.text
    assert 'href="/app/users"' in client.get("/app").text


def test_global_admin_chooses_an_organization(client):
    sign_in(client, ROOT)

    listing = client.get("/app/users")

    assert MEMBERS in listing.text and f"/app/organizations/{GLOBEX}/users" in listing.text
    assert client.get(f"/app/organizations/{GLOBEX}/users").status_code == 200


@pytest.mark.parametrize("email", [ACME_AGENT, ACME_CLIENT])
def test_roles_are_enforced_beyond_the_interface(client, mailbox, email):
    sign_in(client, email)

    assert 'href="/app/users"' not in client.get("/app").text
    assert client.get(MEMBERS).status_code == 403
    assert send_invitation(client, email=INVITEE, role="org_admin").status_code == 403
    assert mailbox.messages_to(INVITEE) == []


def test_other_organizations_are_not_found(client, mailbox):
    sign_in(client, ACME_ADMIN)

    page = client.get(f"/app/organizations/{GLOBEX}/users")
    posted = send_invitation(
        client, f"/app/organizations/{GLOBEX}/invitations", email=INVITEE, role="agent"
    )

    assert (page.status_code, posted.status_code) == (404, 404)
    assert "nuria" not in page.text and mailbox.messages_to(INVITEE) == []


@pytest.mark.parametrize("path", ["/app/users", MEMBERS])
def test_anonymous_visitors_are_sent_to_sign_in(client, path):
    response = client.get(path, follow_redirects=False)

    assert response.headers["location"] == "/app/login"


def test_invite_form_requires_the_session_csrf_token(client, mailbox, db_all):
    sign_in(client, ACME_ADMIN)
    anonymous = csrf_from(client.get("/app/login"))
    data = {"email": INVITEE, "role": "agent"}

    results = [
        client.post(INVITE, data=data),
        client.post(INVITE, data={**data, "csrf_token": "falso"}),
        client.post(INVITE, data={**data, "csrf_token": anonymous}),
    ]

    assert [r.status_code for r in results] == [403] * 3
    assert db_all(Invitation) == [] and mailbox.messages_to(INVITEE) == []


def test_invite_form_sends_the_invitation(client, mailbox):
    sign_in(client, ACME_ADMIN)

    response = send_invitation(client, email=INVITEE, role="agent")

    assert response.headers["location"] == f"{MEMBERS}?notice=invited"
    assert "Invitación enviada." in client.get(response.headers["location"]).text
    assert invitation_token(mailbox)


@pytest.mark.parametrize(
    "data,status",
    [
        ({"email": INVITEE, "role": "global_admin"}, 422),
        ({"email": "mal", "role": "agent"}, 422),
        ({"email": ACME_CLIENT, "role": "agent"}, 409),
    ],
)
def test_invite_form_errors(client, db_all, data, status):
    sign_in(client, ACME_ADMIN)

    assert send_invitation(client, **data).status_code == status
    assert db_all(Invitation) == []


def test_accepting_from_the_panel(client, mailbox, db_all):
    invite(client, headers_for(client, ACME_ADMIN))
    token = invitation_token(mailbox)
    page = client.get("/app/invitations/accept")
    assert "/app/static/invitation.js" in page.text
    assert client.get("/app/static/invitation.js").status_code == 200

    forged = client.post(
        "/app/invitations/accept",
        data={"token": token, "name": "Nora", "password": PASSWORD},
    )
    assert forged.status_code == 403
    assert not [u for u in db_all(User) if u.email == INVITEE]

    done = submit(
        client, "/app/invitations/accept", token=token, name="Nora Gil", password=PASSWORD
    )

    assert done.headers["location"] == "/app/login?notice=invitation-accepted"
    assert [u.organization_id for u in db_all(User) if u.email == INVITEE] == [ACME]


def test_member_names_are_escaped(client, mailbox):
    invite(client, headers_for(client, ACME_ADMIN))
    accept(client, invitation_token(mailbox), name="<script>alert(1)</script>")
    sign_in(client, ACME_ADMIN)

    page = client.get(MEMBERS)

    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
