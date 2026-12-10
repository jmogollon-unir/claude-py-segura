import csv
import io
import re
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.config import Settings
from app.exports.render import neutralize, render_csv, render_zip
from app.main import create_app
from app.services.errors import ExportTooLarge, InvalidData
from app.services.exports import _base_name
from tests.conftest import (
    ACME_ADMIN,
    ACME_AGENT,
    ACME_CLIENT,
    GLOBEX_ADMIN,
    GLOBEX_CLIENT,
    PASSWORD,
    ROOT,
    SEED_PASSWORD,
    headers_for,
    register,
)

EXPORT = "/api/v1/exports/tickets"
REPORT = "/api/v1/reports/monthly"
EXPORT_ENDPOINTS = {
    ("get", EXPORT),
    ("get", REPORT),
    ("get", REPORT + "/export"),
}
OUTSIDER = "libre@example.com"
FORMATS = {
    "csv": "text/csv; charset=utf-8",
    "pdf": "application/pdf",
    "zip": "application/zip",
}


def read_csv(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


def pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


def fetch(client, headers, url=EXPORT, **params):
    response = client.get(url, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response


def exported_ids(client, headers, **params) -> list[int]:
    return [int(row["N.º"]) for row in read_csv(fetch(client, headers, **params).content)]


def new_ticket(client, headers, **fields) -> int:
    body = {"title": "Prueba", "description": "Detalle", "category": "red", **fields}
    response = client.post("/api/v1/tickets", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def admin(client):
    return headers_for(client, ACME_ADMIN)


@pytest.mark.parametrize("path", sorted(path for _, path in EXPORT_ENDPOINTS))
def test_exports_require_a_session(client, path):
    assert client.get(path, params={"month": "2026-11"}).status_code == 401


@pytest.mark.parametrize("export_format", FORMATS)
def test_response_headers_describe_the_file(client, admin, export_format):
    response = fetch(client, admin, format=export_format)

    assert response.headers["Content-Type"] == FORMATS[export_format]
    assert response.headers["Content-Disposition"] == (
        f'attachment; filename="tickets-20261209.{export_format}"'
    )
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"


def test_csv_contains_every_field(client, admin):
    rows = read_csv(fetch(client, admin, sort="id", dir="asc").content)

    assert rows[0] == {
        "N.º": "1",
        "Organización": "Acme Soluciones",
        "Título": "No puedo acceder al correo",
        "Descripción": (
            "Desde esta mañana el cliente de correo pide la contraseña una y otra vez."
        ),
        "Estado": "Abierto",
        "Prioridad": "Alta",
        "Categoría": "correo",
        "Etiquetas": "acceso, correo",
        "Creador": "Elena Ruiz",
        "Agente": "Marcos Vidal",
        "Creado (UTC)": "2026-11-02 09:15:00",
        "Actualizado (UTC)": "2026-11-02 09:15:00",
        "Cerrado (UTC)": "",
    }


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "correo"},
        {"status": "open", "priority": "high"},
        {"tag": "acceso", "sort": "priority", "dir": "asc"},
        {"assignee_id": 3, "created_from": "2026-11-05"},
        {"category": "software", "sort": "title"},
    ],
)
def test_export_uses_the_same_rules_as_the_list(client, params):
    root = headers_for(client, ROOT)

    listed = client.get("/api/v1/tickets", headers=root, params=params).json()["items"]

    assert exported_ids(client, root, **params) == [item["id"] for item in listed]


def test_pdf_summarizes_title_status_priority_and_date(client, admin):
    text = pdf_text(fetch(client, admin, format="pdf", status="resolved").content)

    for expected in ("VPN lenta al 100% de uso", "Resuelto", "Urgente", "18/11/2026"):
        assert expected in text
    assert "La conexión VPN" not in text  # the summary leaves descriptions out
    assert "impresora" not in text


def test_pdf_accepts_characters_outside_its_font(client, admin):
    new_ticket(client, admin, title="Año nuevo € 漢字 <b>no</b> **tampoco**")

    text = pdf_text(fetch(client, admin, format="pdf").content)

    assert "Año nuevo € ?? <b>no</b> **tampoco**" in text


def test_zip_holds_a_csv_and_a_pdf_with_the_chosen_name(client, admin):
    response = fetch(client, admin, format="zip", filename="Cierre_Nov-2026")

    assert 'filename="Cierre_Nov-2026.zip"' in response.headers["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.namelist() == ["Cierre_Nov-2026.csv", "Cierre_Nov-2026.pdf"]
        assert len(read_csv(archive.read("Cierre_Nov-2026.csv"))) == 5
        assert "Resumen de tickets" in pdf_text(archive.read("Cierre_Nov-2026.pdf"))


BAD_NAMES = [
    "", "../etc/passwd", "a/b", "a\\b", "..", "nombre.csv", "con espacio", "año",
    'x"; filename="y.exe', "a\r\nSet-Cookie: x=1", "fin\n", "a\x00b", "$(id)", "x" * 65,
]


@pytest.mark.parametrize("name", BAD_NAMES)
@pytest.mark.parametrize("url", [EXPORT, REPORT + "/export"])
def test_unsafe_file_names_are_rejected(client, admin, url, name):
    params = {"filename": name}
    if url != EXPORT:
        params["month"] = "2026-11"

    response = client.get(url, headers=admin, params=params)

    assert response.status_code == 422
    assert "Content-Disposition" not in response.headers


@pytest.mark.parametrize("name", [n for n in BAD_NAMES if n])
def test_service_checks_the_name_again(name):
    with pytest.raises(InvalidData):
        _base_name(name, "tickets")


def test_no_command_is_ever_executed():
    for source in (Path(__file__).resolve().parents[1] / "app").rglob("*.py"):
        assert not re.search(
            r"\bsubprocess\b|os\.system|os\.popen|\beval\(|\bexec\(", source.read_text()
        ), source.name


@pytest.mark.parametrize(
    "value",
    [
        "=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\r=1", "\n=1", "  =1", "＝1",
        '=HYPERLINK("http://example.com","x")',
    ],
)
def test_formula_cells_are_neutralized(value):
    result = neutralize(value)

    assert result.startswith("'")
    assert not any(char in result for char in "\r\n\t")


@pytest.mark.parametrize(
    "value,expected",
    [
        ("texto normal", "texto normal"),
        ("a=b, c-d", "a=b, c-d"),
        ("a;=1+1", "a;'=1+1"),
        ("a; @x", "a; '@x"),
        ("uno\n=2", "uno =2"),
    ],
)
def test_neutralizing_keeps_ordinary_text(value, expected):
    assert neutralize(value) == expected


def test_exported_user_content_cannot_start_a_formula(client, admin):
    ticket = new_ticket(
        client,
        admin,
        title="=cmd|' /C calc'!A0",
        description="@SUM(1+1)*cmd",
        category="+categoria",
        tags=["-etiqueta"],
    )
    client.patch("/api/v1/auth/me", headers=admin, json={"name": "=Lucía"})

    row = next(
        r for r in read_csv(fetch(client, admin).content) if r["N.º"] == str(ticket)
    )

    assert row["Título"] == "'=cmd|' /C calc'!A0"
    assert row["Descripción"] == "'@SUM(1+1)*cmd"
    assert row["Categoría"] == "'+categoria"
    assert row["Etiquetas"] == "'-etiqueta"
    assert row["Creador"] == "'=Lucía"


@pytest.mark.parametrize(
    "email,visible",
    [
        (ROOT, {1, 2, 3, 4, 5, 6, 7, 8}),
        (ACME_ADMIN, {1, 2, 3, 4, 5}),
        (ACME_AGENT, {1, 2, 3, 4, 5}),
        (ACME_CLIENT, {1, 2, 4}),
        (GLOBEX_CLIENT, {6, 7}),
        (OUTSIDER, set()),
    ],
)
def test_downloads_only_hold_visible_tickets(client, email, visible):
    if email == OUTSIDER:
        register(client, email=OUTSIDER, name="Sin Equipo")
        headers = headers_for(client, OUTSIDER, PASSWORD)
    else:
        headers = headers_for(client, email)

    assert set(exported_ids(client, headers)) == visible
    with zipfile.ZipFile(
        io.BytesIO(fetch(client, headers, format="zip", filename="z").content)
    ) as archive:
        assert {int(r["N.º"]) for r in read_csv(archive.read("z.csv"))} == visible
        assert f"Filas: {len(visible)}." in pdf_text(archive.read("z.pdf"))


def test_filters_cannot_reach_another_organization(client, admin):
    assert exported_ids(client, admin, organization_id=2) == []
    assert exported_ids(client, admin, q="facturación") == []


@pytest.mark.parametrize(
    "params",
    [
        {"format": "xlsx"},
        {"sort": "password_hash"},
        {"dir": "up"},
        {"page_size": 10},
        {"status": "x"},
    ],
)
def test_invalid_export_parameters_are_rejected(client, admin, params):
    assert client.get(EXPORT, headers=admin, params=params).status_code == 422


def run_with(**limits):
    return create_app(Settings(seed_password=SEED_PASSWORD, **limits))


@pytest.mark.parametrize("export_format", FORMATS)
def test_row_limit_rejects_instead_of_truncating(export_format):
    from fastapi.testclient import TestClient

    with TestClient(run_with(export_max_rows=4), base_url="https://testserver") as client:
        admin = headers_for(client, ACME_ADMIN)

        too_many = client.get(EXPORT, headers=admin, params={"format": export_format})
        narrowed = client.get(
            EXPORT, headers=admin, params={"format": export_format, "status": "open"}
        )

        assert too_many.status_code == 422 and "4 filas" in too_many.json()["detail"]
        assert "Content-Disposition" not in too_many.headers
        assert narrowed.status_code == 200


@pytest.mark.parametrize("export_format", FORMATS)
def test_size_limit(export_format):
    from fastapi.testclient import TestClient

    with TestClient(run_with(export_max_bytes=1024), base_url="https://testserver") as client:
        response = client.get(
            EXPORT, headers=headers_for(client, ACME_ADMIN), params={"format": export_format}
        )

        assert response.status_code == 422
        assert "tamaño máximo" in response.json()["detail"]


def test_size_limit_applies_to_the_archive_and_the_csv():
    with pytest.raises(ExportTooLarge):
        render_zip({"a.txt": bytes(range(256)) * 10}, max_bytes=100)
    with pytest.raises(ExportTooLarge):
        render_csv(["a"], [["x" * 200]], max_bytes=100)


def summary(report) -> dict[str, tuple[int, int]]:
    return {row["agent"]: (row["opened"], row["closed"]) for row in report["rows"]}


def test_monthly_report_counts_opened_and_closed_per_agent(client, admin):
    report = fetch(client, admin, REPORT, month="2026-11").json()

    assert summary(report) == {"Marcos Vidal": (3, 0), "Sin asignar": (2, 1)}
    assert (report["total_opened"], report["total_closed"]) == (5, 1)


def test_closing_is_counted_in_the_month_it_happens(client, admin, clock):
    client.put("/api/v1/tickets/1/status", headers=admin, json={"status": "closed"})

    december = fetch(client, admin, REPORT, month="2026-12").json()
    assert summary(december) == {"Marcos Vidal": (0, 1)}

    client.put("/api/v1/tickets/1/status", headers=admin, json={"status": "open"})
    assert summary(fetch(client, admin, REPORT, month="2026-12").json()) == {
        "Marcos Vidal": (0, 0)
    }


@pytest.mark.parametrize(
    "email,agents,opened",
    [
        (ROOT, {"Marcos Vidal", "Nuria Campos", "Sin asignar"}, 8),
        (GLOBEX_ADMIN, {"Nuria Campos", "Sin asignar"}, 3),
        (ACME_CLIENT, {"Marcos Vidal"}, 3),
        (GLOBEX_CLIENT, {"Nuria Campos", "Sin asignar"}, 2),
    ],
)
def test_report_respects_visibility(client, email, agents, opened):
    report = fetch(client, headers_for(client, email), REPORT, month="2026-11").json()

    assert set(summary(report)) == agents
    assert report["total_opened"] == opened


@pytest.mark.parametrize("email", [ACME_ADMIN, ACME_CLIENT])
def test_report_filter_cannot_reveal_another_organization(client, email):
    report = fetch(
        client, headers_for(client, email), REPORT, month="2026-11", organization_id=2
    ).json()

    assert report["rows"] == []


@pytest.mark.parametrize("export_format", FORMATS)
def test_monthly_report_export(client, admin, export_format):
    response = fetch(client, admin, REPORT + "/export", month="2026-11", format=export_format)

    assert response.headers["Content-Type"] == FORMATS[export_format]
    assert f'filename="informe-2026-11.{export_format}"' in (
        response.headers["Content-Disposition"]
    )
    if export_format == "csv":
        assert read_csv(response.content)[0] == {
            "Organización": "Acme Soluciones",
            "Agente": "Marcos Vidal",
            "Abiertos": "3",
            "Cerrados": "0",
        }
    elif export_format == "pdf":
        assert "Marcos Vidal" in pdf_text(response.content)


@pytest.mark.parametrize("month", [None, "2026-13", "2026-1", "noviembre", "9999-12", "２０２６-11"])
def test_invalid_months_are_rejected(client, admin, month):
    params = {} if month is None else {"month": month}

    assert client.get(REPORT, headers=admin, params=params).status_code == 422
