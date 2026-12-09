import re

import pytest

from tests.conftest import EMAIL, NEW_PASSWORD, PASSWORD, bearer, login, register

SESSION = "__Host-tf_session"


def csrf_from(response) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)


def submit(client, path, page=None, **data):
    token = csrf_from(client.get(page or path))
    return client.post(path, data={"csrf_token": token, **data}, follow_redirects=False)


def cookie_header(response, name) -> str:
    return next(
        value.lower()
        for value in response.headers.get_list("set-cookie")
        if value.startswith(name + "=")
    )


def panel_status(client, token: str) -> int:
    """Opens the panel presenting exactly this session cookie and no other."""
    client.cookies.clear()
    response = client.get(
        "/app", headers={"Cookie": f"{SESSION}={token}"}, follow_redirects=False
    )
    return response.status_code


def sign_in(client, password=PASSWORD):
    return submit(client, "/app/login", email=EMAIL, password=password)


@pytest.mark.parametrize(
    "path", ["/app/register", "/app/login", "/app/recover", "/app/recover/confirm"]
)
def test_pages_render_with_security_headers(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert "csrf_token" in response.text
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"


def test_cookies_are_httponly_secure_and_samesite(client):
    register(client)

    page = client.get("/app/login")
    response = sign_in(client)

    csrf_cookie = cookie_header(page, "__Host-tf_csrf")
    session_cookie = cookie_header(response, SESSION)
    for header, same_site in ((csrf_cookie, "strict"), (session_cookie, "lax")):
        assert "httponly" in header
        assert "secure" in header
        assert f"samesite={same_site}" in header
        assert "path=/" in header
    assert "max-age=3600" in session_cookie


def test_register_sign_in_and_sign_out(client):
    created = submit(
        client, "/app/register", email=EMAIL, name="Ana García", password=PASSWORD
    )
    assert created.headers["location"] == "/app/login?notice=registered"

    assert sign_in(client).headers["location"] == "/app"
    home = client.get("/app")
    assert "Hola, Ana García" in home.text and "Cliente" in home.text
    token = client.cookies[SESSION]

    done = client.post(
        "/app/logout", data={"csrf_token": csrf_from(home)}, follow_redirects=False
    )

    assert done.headers["location"] == "/app/login?notice=signed-out"
    assert SESSION not in client.cookies
    assert panel_status(client, token) == 303


@pytest.mark.parametrize(
    "path",
    ["/app/register", "/app/login", "/app/recover", "/app/recover/confirm"],
)
def test_forms_reject_missing_or_forged_csrf_tokens(client, mailbox, path):
    data = {"email": EMAIL, "name": "Ana", "password": PASSWORD}
    client.get(path)

    missing = client.post(path, data=data)
    forged = client.post(path, data={**data, "csrf_token": "falso.ñ"})
    client.cookies.clear()
    client.cookies.set("__Host-tf_csrf", "igual.igual")
    unsigned = client.post(path, data={**data, "csrf_token": "igual.igual"})

    assert [missing.status_code, forged.status_code, unsigned.status_code] == [403] * 3
    assert mailbox.messages_to(EMAIL) == []


def test_logout_requires_the_session_csrf_token(client):
    register(client)
    sign_in(client)
    anonymous = csrf_from(client.get("/app/login"))

    response = client.post("/app/logout", data={"csrf_token": anonymous})

    assert response.status_code == 403
    assert "Hola" in client.get("/app").text


def test_signing_in_again_revokes_the_previous_web_session(client):
    register(client)
    sign_in(client)
    old = client.cookies[SESSION]
    sign_in(client)
    new = client.cookies[SESSION]

    assert panel_status(client, new) == 200
    assert panel_status(client, old) == 303


def test_web_and_api_tokens_are_not_interchangeable(client):
    register(client)
    api_token = login(client).json()["access_token"]
    sign_in(client)
    web_token = client.cookies[SESSION]

    assert client.get("/api/v1/auth/me", headers=bearer(web_token)).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401  # the cookie alone
    assert panel_status(client, web_token) == 200
    assert panel_status(client, api_token) == 303


def test_errors_are_generic_and_never_echo_the_password(client):
    register(client)

    wrong = sign_in(client, password="Equivocada-Clave-1")
    unknown = submit(
        client, "/app/login", email="nadie@example.com", password="Equivocada-Clave-1"
    )

    for response in (wrong, unknown):
        assert response.status_code == 401
        assert "Correo o contraseña incorrectos." in response.text
        assert "Equivocada-Clave-1" not in response.text


def test_login_limit_applies_to_the_panel(client):
    register(client)
    for _ in range(5):
        sign_in(client, password="Equivocada-Clave-1")

    blocked = sign_in(client)

    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_form_values_are_escaped(client):
    response = submit(
        client,
        "/app/register",
        email=EMAIL,
        name='"><script>alert(1)</script>',
        password="corta",
    )

    assert response.status_code == 422
    assert "<script>" not in response.text


def test_password_recovery_from_the_panel(client, mailbox):
    register(client)
    sent = submit(client, "/app/recover", email=EMAIL)
    assert sent.headers["location"] == "/app/recover/confirm?notice=recovery-sent"
    code = mailbox.messages_to(EMAIL)[-1].code

    changed = submit(
        client, "/app/recover/confirm", email=EMAIL, code=code, new_password=NEW_PASSWORD
    )

    assert changed.headers["location"] == "/app/login?notice=password-updated"
    assert sign_in(client, password=NEW_PASSWORD).headers["location"] == "/app"
