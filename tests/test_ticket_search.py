import pytest
from sqlalchemy import event

from app.models import Ticket, TicketPriority, TicketStatus
from app.schemas.tickets import SortField
from tests.conftest import ACME_ADMIN, ROOT, headers_for

TICKETS = "/api/v1/tickets"


@pytest.fixture
def root(client):
    return headers_for(client, ROOT)


def ids(client, headers, **params) -> list[int]:
    response = client.get(TICKETS, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return sorted(item["id"] for item in response.json()["items"])


@pytest.mark.parametrize(
    "term,expected",
    [
        ("correo", [1, 8]),  # title or description
        ("IMPRESIÓN", [2]),
        ("impresión", [2]),
        ("lenta", [4]),
        ("100%", [4]),
        ("%", [4]),  # a literal percent sign, not a wildcard
        ("_", []),
        ("' OR 1=1 --", []),
        ('"; DROP TABLE tickets; --', []),
        ("no existe", []),
    ],
)
def test_free_text_search(client, root, db_all, term, expected):
    assert ids(client, root, q=term) == expected
    assert len(db_all(Ticket)) == 8


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"status": "open"}, [1, 6, 7]),
        ({"priority": "urgent"}, [4, 8]),
        ({"category": "CORREO"}, [1, 8]),
        ({"tag": "acceso"}, [1, 4]),
        ({"assignee_id": 3}, [1, 2, 4]),
        ({"organization_id": 2}, [6, 7, 8]),
        ({"created_from": "2026-11-20"}, [5, 8]),
        ({"created_to": "2026-11-03"}, [1, 6]),
        ({"created_from": "2026-11-05", "created_to": "2026-11-10"}, [2, 3]),
        ({"status": "open", "priority": "high"}, [1, 6]),
        ({"status": "open", "priority": "high", "category": "software"}, [6]),
        ({"q": "correo", "tag": "correo", "assignee_id": 6}, [8]),
        ({"status": "closed", "priority": "urgent"}, []),
    ],
)
def test_filters_combine(client, root, params, expected):
    assert ids(client, root, **params) == expected


@pytest.mark.parametrize("direction", ["asc", "desc"])
@pytest.mark.parametrize("field", list(SortField))
def test_sorting_by_every_allowed_field(client, root, field, direction):
    response = client.get(TICKETS, headers=root, params={"sort": field, "dir": direction})
    items = response.json()["items"]

    def key(item):
        value = item[field]
        if field is SortField.PRIORITY:
            value = list(TicketPriority).index(value)
        elif field is SortField.STATUS:
            value = list(TicketStatus).index(value)
        elif field in (SortField.TITLE, SortField.DESCRIPTION):
            value = value.casefold()
        elif value is None:
            value = -1  # SQLite sorts missing values first
        return (value, item["id"])

    assert len(items) == 8
    assert items == sorted(items, key=key, reverse=direction == "desc")


def test_newest_first_by_default(client, root):
    items = client.get(TICKETS, headers=root).json()["items"]

    assert [item["id"] for item in items] == [5, 8, 4, 7, 3, 2, 6, 1]


@pytest.mark.parametrize(
    "query",
    [
        "sort=password_hash",
        "sort=id;DROP TABLE tickets",
        "sort=(SELECT 1)",
        "sort=tags",
        "sort=Title",
        "dir=ASC",
        "dir=asc, id",
        "dir=up",
        "status=1 OR 1=1",
        "priority=top",
        "assignee_id=abc",
        "created_from=ayer",
        "created_from=2026-12-02&created_to=2026-12-01",
        "q=" + "x" * 201,
        "tag=a b",
        "page=0",
        "page_size=0",
        "page_size=101",
        "page=99999999999999999999",
        "unknown=1",
    ],
)
def test_invalid_query_parameters_are_rejected(client, root, query):
    assert client.get(f"{TICKETS}?{query}", headers=root).status_code == 422


def test_pagination(client, root):
    params = {"sort": "id", "dir": "asc", "page_size": 3}

    pages = [
        client.get(TICKETS, headers=root, params={**params, "page": n}).json()
        for n in (1, 2, 3, 4)
    ]

    assert [[i["id"] for i in p["items"]] for p in pages] == [[1, 2, 3], [4, 5, 6], [7, 8], []]
    assert {(p["total"], p["pages"], p["page_size"]) for p in pages} == {(8, 3, 3)}


def test_page_size_is_capped_at_one_hundred(app, client, clock):
    admin = headers_for(client, ACME_ADMIN)
    with app.state.session_factory() as session:
        session.add_all(
            Ticket(
                organization_id=1,
                creator_id=2,
                title=f"Masivo {n}",
                description="x",
                priority=TicketPriority.LOW,
                status=TicketStatus.OPEN,
                category="red",
                created_at=clock(),
                updated_at=clock(),
            )
            for n in range(120)
        )
        session.commit()

    full = client.get(TICKETS, headers=admin, params={"page_size": 100}).json()

    assert (len(full["items"]), full["total"], full["pages"]) == (100, 125, 2)
    assert len(client.get(TICKETS, headers=admin).json()["items"]) == 20


def test_user_input_only_reaches_sql_as_parameters(app, client, root):
    statements = []

    def record(_conn, _cursor, statement, parameters, _context, _many):
        statements.append((statement, str(parameters)))

    engine = app.state.session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        ids(client, root, q="marca'buscada", category="marca'categoria", tag="marcaetiqueta")
    finally:
        event.remove(engine, "before_cursor_execute", record)

    sql = " ".join(statement for statement, _ in statements)
    bound = " ".join(parameters for _, parameters in statements)
    assert "marca" not in sql
    for marker in ("buscada", "categoria", "marcaetiqueta"):
        assert marker in bound
