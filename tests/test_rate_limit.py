from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from fastapi.testclient import TestClient

from app.security.rate_limit import RateLimiter
from tests.conftest import BASE_URL, PASSWORD, login, register

BAD = "Equivocada-Clave-1"


def fail(client, times, email="ana@example.com"):
    return [login(client, email=email, password=BAD).status_code for _ in range(times)]


def test_repeated_failures_block_even_the_right_password(client):
    register(client)
    assert fail(client, 5) == [401] * 5

    blocked = login(client)

    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "900"


def test_unknown_email_is_limited_in_the_same_way(client):
    assert fail(client, 6, email="nadie@example.com") == [401] * 5 + [429]


def test_block_ends_after_the_window(client, clock):
    register(client)
    fail(client, 5)

    clock.advance(minutes=15)

    assert login(client).status_code == 200


def test_success_clears_the_failure_count(client):
    register(client)
    fail(client, 4)
    assert login(client).status_code == 200

    assert fail(client, 5) == [401] * 5


def test_one_address_cannot_spray_many_accounts(client, settings):
    codes = [
        login(client, email=f"user{n}@example.com", password=BAD).status_code
        for n in range(settings.login_max_attempts_per_ip + 1)
    ]

    assert codes[-2:] == [401, 429]


def test_one_account_is_protected_across_addresses(app, client):
    register(client)
    for host in range(4):
        other = TestClient(app, base_url=BASE_URL, client=(f"10.0.0.{host}", 5000))
        assert fail(other, 5) == [401] * 5

    fresh = TestClient(app, base_url=BASE_URL, client=("10.0.1.1", 5000))

    assert login(fresh, password=PASSWORD).status_code == 429


def test_parallel_attempts_cannot_exceed_the_limit(clock):
    limiter = RateLimiter(clock, timedelta(minutes=1))

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _: limiter.acquire([(("k",), 5)]), range(100)))

    assert results.count(None) == 5
