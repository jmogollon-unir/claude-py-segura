import html
import re
from pathlib import Path

import pytest

from app.models import Ticket
from tests.conftest import (
    ACME,
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    ROOT,
    SEED_PASSWORD,
    headers_for,
)
from tests.test_web import csrf_from, submit

LIST = "/app/tickets"
NEW = "/app/tickets/new"
FORM = {
    "title": "Teclado roto",
    "description": "Varias teclas no responden.",
    "priority": "low",
    "category": "hardware",
    "tags": "teclado, oficina",
}


def sign_in(client, email):
    response = submit(client, "/app/login", email=email, password=SEED_PASSWORD)
    assert response.status_code == 303


def post(client, path, **data):
    token = csrf_from(client.get("/app"))
    return client.post(path, data={"csrf_token": token, **data}, follow_redirects=False)


def listed(page) -> set[int]:
    return {int(n) for n in re.findall(r'href="/app/tickets/(\d+)/edit"', page.text)}


@pytest.mark.parametrize(
    "email,visible",
    [(ACME_CLIENT, {1, 2, 4}), (ACME_AGENT, {1, 2, 3, 4, 5}), (ROOT, set(range(1, 9)))],
)
def test_list_respects_the_role(client, email, visible):
    sign_in(client, email)

    page = client.get(LIST)

    assert page.status_code == 200
    assert listed(page) == visible
    assert ('name="assignee_id"' in page.text) is (email != ACME_CLIENT)
    assert 'href="/app/tickets"' in client.get("/app").text


def test_search_form_filters_and_keeps_its_values(client):
    sign_in(client, ACME_ADMIN)
    empty = dict.fromkeys(
        ["status", "priority", "category", "tag", "assignee_id", "created_from", "created_to"],
        "",
    )

    page = client.get(LIST, params={**empty, "q": "correo", "sort": "title", "dir": "asc"})

    assert listed(page) == {1}
    assert 'name="q" maxlength="200" value="correo"' in page.text
    assert listed(client.get(LIST, params={"status": "closed"})) == {5}


def test_invalid_filters_show_an_error_without_results(client):
    sign_in(client, ACME_ADMIN)

    page = client.get(LIST, params={"sort": "password_hash", "page_size": "1000"})

    assert page.status_code == 422
    assert "Revisa los filtros" in page.text and listed(page) == set()


def test_pagination_links_keep_the_filters(client):
    sign_in(client, ACME_ADMIN)

    first = client.get(LIST, params={"page_size": "2", "sort": "id", "dir": "asc", "q": "a"})
    link = html.unescape(re.search(r'href="([^"]+)">Siguiente', first.text).group(1))
    second = client.get(link)

    assert "q=a" in link and "page=2" in link and "page_size=2" in link
    assert listed(first) and listed(second) and not listed(first) & listed(second)


def test_create_and_edit(client, db_all):
    sign_in(client, ACME_CLIENT)

    created = post(client, NEW, **FORM)

    assert created.headers["location"] == "/app/tickets/9/edit?notice=ticket-created"
    page = client.get(created.headers["location"])
    assert "Ticket creado." in page.text and 'value="oficina, teclado"' in page.text

    saved = post(client, "/app/tickets/9/edit", **{**FORM, "title": "Teclado sustituido"})

    assert saved.headers["location"] == "/app/tickets/9/edit?notice=ticket-saved"
    ticket = db_all(Ticket)[-1]
    assert (ticket.title, ticket.organization_id) == ("Teclado sustituido", ACME)


def test_global_admin_picks_the_organization(client, db_all):
    sign_in(client, ROOT)
    assert 'name="organization_id"' in client.get(NEW).text

    assert post(client, NEW, organization_id="2", **FORM).status_code == 303
    assert db_all(Ticket)[-1].organization_id == 2
    assert post(client, NEW, organization_id="dos", **FORM).status_code == 422


@pytest.mark.parametrize(
    "change", [{"title": ""}, {"priority": "x"}, {"tags": "con espacio"}, {"category": ""}]
)
def test_form_validation(client, db_all, change):
    sign_in(client, ACME_CLIENT)

    assert post(client, NEW, **{**FORM, **change}).status_code == 422
    assert post(client, "/app/tickets/1/edit", **{**FORM, **change}).status_code == 422
    assert [t.title for t in db_all(Ticket)][0] == "No puedo acceder al correo"
    assert len(db_all(Ticket)) == 8


@pytest.mark.parametrize("ticket_id", [3, 6, 999])  # colleague's, foreign and missing
def test_other_tickets_are_not_found(client, db_all, ticket_id):
    sign_in(client, ACME_CLIENT)
    path = f"/app/tickets/{ticket_id}/edit"
    titles = [t.title for t in db_all(Ticket)]

    page = client.get(path)

    assert page.status_code == 404
    assert post(client, path, **FORM).status_code == 404
    assert post(client, path, **{**FORM, "title": ""}).status_code == 404
    assert [t.title for t in db_all(Ticket)] == titles


@pytest.mark.parametrize("path", [LIST, NEW, "/app/tickets/1/edit"])
def test_anonymous_visitors_are_sent_to_sign_in(client, path):
    assert client.get(path, follow_redirects=False).headers["location"] == "/app/login"


@pytest.mark.parametrize("path", [NEW, "/app/tickets/1/edit"])
def test_forms_require_the_session_csrf_token(client, db_all, path):
    sign_in(client, ACME_CLIENT)
    titles = [t.title for t in db_all(Ticket)]

    assert client.post(path, data=FORM).status_code == 403
    assert client.post(path, data={**FORM, "csrf_token": "falso"}).status_code == 403
    assert [t.title for t in db_all(Ticket)] == titles


def test_user_content_is_escaped(client):
    attack = '"><img src=x onerror=alert(1)>'
    textarea_attack = "</textarea><script>alert(2)</script>"
    response = client.post(
        "/api/v1/tickets",
        headers=headers_for(client, ACME_CLIENT),
        json={"title": attack, "description": textarea_attack, "category": "<b>x</b>"},
    )
    assert response.status_code == 201
    sign_in(client, ACME_ADMIN)

    pages = [
        client.get(LIST),
        client.get("/app/tickets/9/edit"),
        client.get(LIST, params={"q": attack, "category": "<b>x</b>"}),
    ]

    for page in pages:
        assert page.status_code == 200
        assert "<img src=x" not in page.text
        assert "<script>alert" not in page.text
        assert "<b>x</b>" not in page.text
    assert "&lt;script&gt;" in pages[1].text


def test_templates_never_disable_escaping():
    templates = Path(__file__).resolve().parents[1] / "app" / "templates"

    for template in templates.glob("*.html"):
        source = template.read_text()
        assert not re.search(r"\|\s*safe\b|autoescape\s+false", source), template.name
