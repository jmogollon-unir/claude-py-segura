import html
import io
import re
import zipfile

import pytest

from tests.conftest import ACME_ADMIN, ACME_CLIENT, SEED_PASSWORD
from tests.test_exports import read_csv
from tests.test_web import csrf_from, submit

PAGE = "/app/export"
TICKETS = "/app/export/tickets"
MONTHLY = "/app/export/monthly"


def sign_in(client, email=ACME_ADMIN):
    response = submit(client, "/app/login", email=email, password=SEED_PASSWORD)
    assert response.status_code == 303


def send(client, path=TICKETS, **data):
    return client.post(path, data={"csrf_token": csrf_from(client.get(PAGE)), **data})


def test_page_offers_format_and_file_name(client):
    sign_in(client)

    page = client.get(PAGE)

    assert page.status_code == 200
    assert 'name="format"' in page.text and 'name="filename"' in page.text
    assert 'name="month"' in page.text
    assert 'href="/app/export"' in client.get("/app").text


def test_list_filters_travel_to_the_export_form(client):
    sign_in(client)
    listing = client.get("/app/tickets", params={"q": "correo", "status": "open"})
    link = html.unescape(re.search(r'href="(/app/export\?[^"]*)"', listing.text).group(1))

    page = client.get(link)

    assert 'name="q" maxlength="200" value="correo"' in page.text
    assert re.search(r'value="open" selected', page.text)


@pytest.mark.parametrize(
    "email,expected", [(ACME_ADMIN, {1, 2, 3, 4, 5}), (ACME_CLIENT, {1, 2, 4})]
)
def test_download_respects_the_role(client, email, expected):
    sign_in(client, email)
    empty = dict.fromkeys(["q", "status", "priority", "category", "tag", "created_from"], "")

    response = send(client, format="csv", filename="mis_tickets", **empty)

    assert response.headers["Content-Disposition"] == (
        'attachment; filename="mis_tickets.csv"'
    )
    assert {int(r["N.º"]) for r in read_csv(response.content)} == expected


def test_monthly_download(client):
    sign_in(client)

    response = send(client, MONTHLY, month="2026-11", format="zip", filename="")

    assert response.headers["Content-Type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.namelist() == ["informe-2026-11.csv", "informe-2026-11.pdf"]


@pytest.mark.parametrize(
    "path,data,message",
    [
        (TICKETS, {"filename": "../fuera"}, "El nombre de archivo solo admite"),
        (TICKETS, {"sort": "password_hash"}, "Revisa los filtros"),
        (MONTHLY, {"month": "2026-99"}, "Elige un mes válido"),
    ],
)
def test_form_errors(client, path, data, message):
    sign_in(client)

    response = send(client, path, **data)

    assert response.status_code == 422 and message in response.text
    assert "Content-Disposition" not in response.headers


@pytest.mark.parametrize("path", [TICKETS, MONTHLY])
def test_forms_require_the_session_csrf_token(client, path):
    sign_in(client)
    data = {"format": "csv", "month": "2026-11"}

    for body in (data, {**data, "csrf_token": "falso"}):
        response = client.post(path, data=body)
        assert response.status_code == 403
        assert "Content-Disposition" not in response.headers


def test_anonymous_visitors_are_sent_to_sign_in(client):
    for response in (
        client.get(PAGE, follow_redirects=False),
        client.post(TICKETS, data={}, follow_redirects=False),
    ):
        assert response.headers["location"] == "/app/login"


def test_query_values_are_escaped(client):
    sign_in(client)

    page = client.get(PAGE, params={"q": '"><script>alert(1)</script>', "filename": '"><i>'})

    assert "<script>alert" not in page.text and '"><i>' not in page.text
