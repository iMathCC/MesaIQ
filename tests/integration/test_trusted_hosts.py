"""Only the names of this machine reach the API and the page: there is no login."""

import pytest
from fastapi.testclient import TestClient

from mesaiq.config import Settings
from mesaiq.main import LOCAL_HOSTS, create_app

# Read before the fixture of conftest.py adds the hosts of the test clients.
PRODUCT_HOSTS = LOCAL_HOSTS


def test_only_loopback_names_are_accepted() -> None:
    assert PRODUCT_HOSTS == ("127.0.0.1", "localhost", "[::1]")


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "LOCALHOST", "[::1]:8000"])
def test_local_names_reach_the_api(settings: Settings, host: str) -> None:
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize(
    "host",
    [
        "evil.test",
        "evil.test:8000",
        "localhost.evil.test",
        "127.0.0.1.evil.test:8000",
        "evil.test@localhost",
        "192.168.0.10:8000",
        "",
    ],
)
def test_other_names_are_refused_before_any_route(settings: Settings, host: str) -> None:
    with TestClient(create_app(settings)) as client:
        for path in ("/api/v1/health", "/api/v1/restaurants", "/docs", "/openapi.json", "/x"):
            assert client.get(path, headers={"host": host}).status_code == 400
        created = client.post("/api/v1/restaurants", json={"name": "x"}, headers={"host": host})
        assert created.status_code == 400


def test_other_names_do_not_reach_the_page(settings: Settings) -> None:
    pytest.importorskip("gradio")
    app = create_app(settings.model_copy(update={"ui_enabled": True}))
    with TestClient(app) as client:
        assert client.get("/app/").status_code == 200
        assert client.get("/app/", headers={"host": "evil.test"}).status_code == 400
