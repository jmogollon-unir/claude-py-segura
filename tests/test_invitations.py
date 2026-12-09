import hashlib
import logging

import pytest

from app.models import Invitation, Role, User
from app.services.errors import Forbidden
from app.services.invitations import InvitationService
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_CLIENT,
    GLOBEX,
    GLOBEX_CLIENT,
    INVITEE,
    LUCIA_ID,
    PASSWORD,
    ROOT,
    accept,
    bearer,
    headers_for,
    invitation_token,
    invite,
    login,
    register,
)

INVALID = {"detail": "La invitación no es válida o ha caducado."}


@pytest.fixture
def admin(client):
    return headers_for(client, ACME_ADMIN)


def test_invitation_creates_a_member_with_the_chosen_role(client, mailbox, admin):
    response = invite(client, admin, email=INVITEE.upper(), role="agent")

    assert response.status_code == 201
    assert response.json() == {
        "email": INVITEE,
        "role": "agent",
        "expires_at": "2026-12-12T12:00:00Z",
    }
    link = mailbox.messages_to(INVITEE)[-1].link
    assert link.startswith("https://localhost:8000/app/invitations/accept#token=")

    member = accept(client, invitation_token(mailbox))

    assert member.status_code == 201
    assert (member.json()["role"], member.json()["organization_id"]) == ("agent", ACME)
    assert login(client, email=INVITEE).status_code == 200


def test_token_is_random_and_only_its_hash_is_stored(client, mailbox, admin, db_all):
    invite(client, admin)
    first = invitation_token(mailbox)
    invite(client, admin, email="otra@example.com")
    second = invitation_token(mailbox, "otra@example.com")

    assert len(first) >= 43 and first != second
    stored = db_all(Invitation)
    assert stored[0].token_hash == hashlib.sha256(first.encode()).hexdigest()
    assert first not in repr([vars(row) for row in stored])


def test_link_works_only_once(client, mailbox, admin):
    invite(client, admin)
    token = invitation_token(mailbox)
    assert accept(client, token).status_code == 201

    again = accept(client, token, password="Otra-Clave-Larga-9")

    assert (again.status_code, again.json()) == (400, INVALID)
    assert login(client, email=INVITEE).status_code == 200


def test_link_expires(client, mailbox, admin, clock, settings):
    invite(client, admin)
    clock.advance(hours=settings.invitation_ttl_hours)

    assert accept(client, invitation_token(mailbox)).json() == INVALID


def test_inviting_again_cancels_the_previous_link(client, mailbox, admin):
    invite(client, admin, role="org_admin")
    old = invitation_token(mailbox)
    invite(client, admin, role="client")

    assert accept(client, old).json() == INVALID
    assert accept(client, invitation_token(mailbox)).json()["role"] == "client"


def test_made_up_token_is_rejected(client):
    assert accept(client, "inventado").json() == INVALID


@pytest.mark.parametrize(
    "extra", [{"role": "global_admin"}, {"organization_id": GLOBEX}, {"email": ROOT}]
)
def test_invitee_cannot_choose_role_organization_or_email(
    client, mailbox, admin, db_all, extra
):
    invite(client, admin, role="client")
    token = invitation_token(mailbox)

    assert accept(client, token, **extra).status_code == 422
    assert not [u for u in db_all(User) if u.email == INVITEE]
    assert accept(client, token).json()["role"] == "client"


def test_global_role_cannot_be_invited(app, client, admin, mailbox, clock, db_all):
    assert invite(client, admin, role="global_admin").status_code == 422
    assert invite(client, headers_for(client, ROOT), role="global_admin").status_code == 422

    # The service refuses it too, independently of the request schema.
    state = app.state
    with state.session_factory() as session, pytest.raises(Forbidden):
        InvitationService(
            session, state.settings, state.passwords, state.limiter, clock
        ).invite(LUCIA_ID, ACME, INVITEE, Role.GLOBAL_ADMIN)

    assert db_all(Invitation) == [] and mailbox.messages_to(INVITEE) == []


def test_weak_password_leaves_the_link_usable(client, mailbox, admin):
    invite(client, admin)
    token = invitation_token(mailbox)

    for password in ("corta", "Nora-Segura-2026"):
        assert accept(client, token, password=password).status_code == 422

    assert accept(client, token).status_code == 201


def test_earlier_self_registration_does_not_survive_acceptance(client, mailbox, admin):
    """Someone registers the address first, hoping to inherit the invited role."""
    squatter = "Clave-De-Tercero-1"
    register(client, email=INVITEE, password=squatter, name="Intruso")
    stolen = login(client, email=INVITEE, password=squatter).json()["access_token"]
    invite(client, admin, role="org_admin")

    assert accept(client, invitation_token(mailbox)).status_code == 201

    assert client.get("/api/v1/auth/me", headers=bearer(stolen)).status_code == 401
    assert login(client, email=INVITEE, password=squatter).status_code == 401
    me = client.get("/api/v1/auth/me", headers=headers_for(client, INVITEE, PASSWORD))
    assert (me.json()["name"], me.json()["organization_id"]) == ("Nora Gil", ACME)


@pytest.mark.parametrize("email", [GLOBEX_CLIENT, ROOT])
def test_accounts_from_elsewhere_are_not_disclosed_or_moved(
    client, mailbox, admin, db_all, email
):
    fresh = invite(client, admin)
    taken = invite(client, admin, email=email)

    assert taken.status_code == fresh.status_code == 201
    assert taken.json().keys() == fresh.json().keys()
    notice = mailbox.messages_to(email)[-1]
    assert notice.link is None and "#token=" not in notice.body
    assert next(u for u in db_all(User) if u.email == email).organization_id != ACME


def test_account_that_joined_elsewhere_meanwhile_cannot_accept(client, mailbox, admin):
    invite(client, admin)
    first = invitation_token(mailbox)
    root = headers_for(client, ROOT)
    invite(client, root, organization=GLOBEX)
    assert accept(client, invitation_token(mailbox)).status_code == 201

    assert accept(client, first).json() == INVALID


def test_current_members_cannot_be_invited(client, admin):
    assert invite(client, admin, email=ACME_CLIENT).status_code == 409


@pytest.mark.parametrize("action", ["deactivate", "demote"])
def test_losing_admin_rights_cancels_pending_invitations(client, mailbox, action):
    root = headers_for(client, ROOT)
    invite(client, headers_for(client, ACME_ADMIN))
    member = f"/api/v1/organizations/{ACME}/users/{LUCIA_ID}"

    if action == "deactivate":
        client.post(f"{member}/deactivate", headers=root)
    else:
        client.patch(f"{member}/role", headers=root, json={"role": "agent"})

    assert accept(client, invitation_token(mailbox)).json() == INVALID


def test_invitations_are_rate_limited_per_inviter(client, admin, settings):
    for n in range(settings.invitations_max_per_user):
        assert invite(client, admin, email=f"p{n}@example.com").status_code == 201

    assert invite(client, admin, email="uno-mas@example.com").status_code == 429


def test_token_and_password_never_reach_the_logs(client, mailbox, admin, caplog):
    caplog.set_level(logging.DEBUG)
    invite(client, admin)
    token = invitation_token(mailbox)
    accept(client, token)

    assert token not in caplog.text and PASSWORD not in caplog.text
    assert token not in repr(mailbox.messages_to(INVITEE))
