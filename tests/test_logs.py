import json
import logging

import pytest

from app.logs import _ForeignFormatter, describe_exception, log_event, mask_email, sanitize
from tests.conftest import (
    ACME_ADMIN,
    ACME_CLIENT,
    NEW_PASSWORD,
    PASSWORD,
    SEED_PASSWORD,
    accept,
    confirm,
    headers_for,
    invitation_token,
    invite,
    login,
    register,
    request_code,
)

TOKEN = "dGhpcy1pcy1hLXZlcnktbG9uZy1yYW5kb20tdG9rZW4tMTIz"


def lines(caplog) -> list[dict]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "ticketflow"]


@pytest.mark.parametrize(
    "value,expected",
    [
        ("elena@acme.example.com", "e***@acme.example.com"),
        ("de a@b.es para c.d+e@f.org.", "de a***@b.es para c***@f.org."),
        ("uno\r\ndos\ttres\x00\x1b[31m", "uno dos tres [31m"),
        ("a b c‮d\x85e", "a b c d e"),
        ("Authorization: Bearer abc.def", "Authorization: Bearer [redacted]"),
        ("password=Secreta123&x=1", "password=[redacted]&x=1"),
        ("{'token': 'abc123'}", "{'token': [redacted]}"),
        ("code: AB12CD34", "code: [redacted]"),
        (f"enlace #{TOKEN}", "enlace #[redacted]"),
        ("$argon2id$v=19$m=65536$abc$def", "[redacted]"),
        ("status_code=500", "status_code=500"),
    ],
)
def test_sanitize(value, expected):
    assert sanitize(value) == expected


def test_sensitive_keys_are_redacted_whole():
    assert sanitize({"password": "x", "Authorization": "y", "n": [{"code": "z"}]}) == {
        "password": "[redacted]",
        "Authorization": "[redacted]",
        "n": [{"code": "[redacted]"}],
    }
    assert mask_email("sin arroba") == "sin arroba"


def test_every_line_is_structured_and_free_of_secrets(client, mailbox, caplog):
    caplog.set_level(logging.DEBUG, logger="ticketflow")
    register(client)
    token = login(client).json()["access_token"]
    login(client, password="Equivocada-Clave-1")
    code = request_code(client, mailbox)
    confirm(client, code)
    admin = headers_for(client, ACME_ADMIN)
    invite(client, admin)
    invitation = invitation_token(mailbox)
    accept(client, invitation)
    client.get("/api/v1/tickets?q=persona.privada@example.com", headers=admin)

    entries = lines(caplog)
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == "ticketflow")

    assert {"request", "request_rejected", "email_sent"} <= {e["event"] for e in entries}
    assert all({"timestamp", "level", "event"} <= set(e) for e in entries)
    secrets = [PASSWORD, NEW_PASSWORD, SEED_PASSWORD, token, code, invitation, "Equivocada"]
    secrets += [admin["Authorization"], "Bearer", "ana@example.com", ACME_ADMIN]
    secrets += ["persona.privada", "q=", "Nora Gil", "Ana García"]
    for secret in secrets:
        assert secret not in text, secret


def test_request_lines_identify_route_and_user_only(client, caplog):
    headers = headers_for(client, ACME_CLIENT)
    caplog.set_level(logging.INFO, logger="ticketflow")
    caplog.clear()

    response = client.get("/api/v1/tickets/1?x=1", headers=headers)

    entry = next(e for e in lines(caplog) if e["event"] == "request")
    assert entry["path"].endswith("/{ticket_id}") and "?" not in entry["path"]
    assert (entry["method"], entry["user_id"]) == ("GET", 4)
    assert entry["request_id"] == response.headers["X-Request-ID"]


def test_user_data_cannot_forge_log_lines(client, caplog):
    caplog.set_level(logging.INFO, logger="ticketflow")
    forged = "/nada%0d%0a%7B%22event%22%3A%22falso%22%7D/maria@example.com"

    client.get(forged)

    record = caplog.records[-1].getMessage()
    assert "\n" not in record and "\r" not in record
    assert json.loads(record)["event"] == "request"
    assert "maria@" not in record


def test_exceptions_are_described_on_one_line():
    try:
        raise ValueError("fallo con ana@example.com\nSEGUNDA línea password=abc")
    except ValueError as error:
        described = describe_exception(error)

    assert described["message"] == "fallo con a***@example.com SEGUNDA línea password=[redacted]"
    assert described["type"] == "ValueError" and described["frames"]


def test_server_messages_get_the_same_treatment():
    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, __file__, 1, "boom %s", ("x@y.es\nz",), None
    )

    entry = json.loads(_ForeignFormatter().format(record))

    assert (entry["event"], entry["message"]) == ("server", "boom x***@y.es z")


def test_server_access_log_is_disabled(client):
    assert logging.getLogger("uvicorn.access").disabled


def test_log_event_sanitizes_every_field(caplog):
    caplog.set_level(logging.INFO, logger="ticketflow")

    log_event("prueba", detail=["a\nb", "c@d.es"], token="abc")

    entry = lines(caplog)[-1]
    assert entry["detail"] == ["a b", "c***@d.es"] and entry["token"] == "[redacted]"
