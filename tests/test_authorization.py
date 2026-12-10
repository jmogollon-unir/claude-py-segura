import pytest

from app.models import Role, User
from app.services.errors import Forbidden
from app.services.users import UserService
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    ELENA_ID,
    GLOBEX_ADMIN,
    LUCIA_ID,
    ROOT,
    headers_for,
    register,
)
from tests.test_exports import EXPORT_ENDPOINTS
from tests.test_ticket_access import TICKET_ENDPOINTS

OUTSIDER = "libre@example.com"  # self-registered, belongs to no organization
ACTORS = [None, ROOT, ACME_ADMIN, GLOBEX_ADMIN, ACME_AGENT, ACME_CLIENT, OUTSIDER]

ORG = "/api/v1/organizations/{organization_id}"
MEMBER = ORG + "/users/{user_id}"

# Expected status for each actor, in the order of ACTORS.
PLATFORM_ONLY = [401, 200, 403, 403, 403, 403, 403]
ORGANIZATION_ONLY_GLOBAL = [401, 200, 403, 404, 403, 403, 404]
ORGANIZATION_ADMINS = [401, 200, 200, 404, 403, 403, 404]


def created(row):
    return [201 if code == 200 else code for code in row]


MATRIX = {
    ("post", "/api/v1/organizations"): (
        {"slug": "initech", "name": "Initech"},
        created(PLATFORM_ONLY),
    ),
    ("get", "/api/v1/organizations"): (None, PLATFORM_ONLY),
    ("get", ORG): (None, ORGANIZATION_ONLY_GLOBAL),
    ("post", ORG + "/deactivate"): (None, ORGANIZATION_ONLY_GLOBAL),
    ("get", ORG + "/users"): (None, ORGANIZATION_ADMINS),
    ("post", ORG + "/invitations"): (
        {"email": "x@example.com", "role": "client"},
        created(ORGANIZATION_ADMINS),
    ),
    ("patch", MEMBER + "/role"): ({"role": "agent"}, ORGANIZATION_ADMINS),
    ("post", MEMBER + "/deactivate"): (None, ORGANIZATION_ADMINS),
    ("post", MEMBER + "/reactivate"): (None, ORGANIZATION_ADMINS),
    # Every administrator may read the audit log, each within their own scope.
    ("get", "/api/v1/audit"): (None, [401, 200, 200, 200, 403, 403, 403]),
}
PUBLIC = {
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/password-recovery"),
    ("post", "/api/v1/auth/password-recovery/confirm"),
    ("post", "/api/v1/invitations/accept"),
}
ANY_SIGNED_IN_USER = {
    ("post", "/api/v1/auth/logout"),
    ("get", "/api/v1/auth/me"),
    ("patch", "/api/v1/auth/me"),
    ("get", "/api/v1/notifications"),
}


def test_every_api_endpoint_has_a_declared_access_rule(app):
    """Adding an endpoint without deciding who may call it fails here."""
    published = {
        (method, path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }

    assert published == set(MATRIX) | PUBLIC | ANY_SIGNED_IN_USER | TICKET_ENDPOINTS | EXPORT_ENDPOINTS


@pytest.mark.parametrize("method,path", sorted(ANY_SIGNED_IN_USER))
def test_personal_endpoints_require_a_session(client, method, path):
    assert client.request(method, path, json={"name": "X"}).status_code == 401


@pytest.mark.parametrize("actor", ACTORS, ids=lambda a: (a or "anonymous").split("@")[0])
@pytest.mark.parametrize("method,path", list(MATRIX), ids=lambda v: v.replace("/", "_"))
def test_access_matrix(client, method, path, actor):
    body, expected = MATRIX[(method, path)]
    if actor == OUTSIDER:
        register(client, email=OUTSIDER, name="Sin Equipo")
        headers = headers_for(client, OUTSIDER, "Correcta-Batería-42")
    else:
        headers = headers_for(client, actor) if actor else {}

    response = client.request(
        method,
        path.format(organization_id=ACME, user_id=ELENA_ID),
        headers=headers,
        json=body,
    )

    assert response.status_code == expected[ACTORS.index(actor)], response.text


def test_role_is_read_again_when_the_operation_runs(app, client, clock, db_all):
    """An administrator demoted after authenticating cannot finish the operation."""
    with app.state.session_factory() as session:
        session.get(User, LUCIA_ID).role = Role.CLIENT
        session.commit()

    with app.state.session_factory() as session, pytest.raises(Forbidden):
        UserService(session, clock).deactivate(LUCIA_ID, ACME, ELENA_ID)

    assert next(u for u in db_all(User) if u.id == ELENA_ID).is_active
