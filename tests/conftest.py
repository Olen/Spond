"""A fake Spond API for the tests."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

from spond.club import SpondClub
from spond.spond import Spond

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from spond import JSONDict

API_URL = "https://api.spond.com/core/v1/"
MOCK_USERNAME, MOCK_PASSWORD = "MOCK_USERNAME", "MOCK_PASSWORD"
MOCK_TOKEN = "MOCK_TOKEN"


@dataclass
class Request:
    """A request that the client has sent."""

    method: str
    path: str
    json: Any = None
    params: JSONDict | None = None
    headers: dict[str, str] | None = None


class FakeResponse:
    def __init__(self, body: Any, status: int) -> None:  # noqa: ANN401
        self.body = body
        self.status = status
        self.ok = status < 400

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        pass

    async def json(self, content_type: str | None = None) -> Any:  # noqa: ANN401
        return self.body

    async def text(self) -> str:
        return json.dumps(self.body)

    async def read(self) -> bytes:
        return self.body


@dataclass
class FakeApi:
    """Answers with the replies that a test has added, and records the requests."""

    replies: dict[tuple[str, str], FakeResponse] = field(default_factory=dict)
    requests: list[Request] = field(default_factory=list)

    def reply(self, method: str, path: str, body: Any, status: int = 200) -> None:  # noqa: ANN401
        self.replies[(method, path)] = FakeResponse(body, status)

    def send(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,  # noqa: ANN401
        params: JSONDict | None = None,
        headers: dict[str, str] | None = None,
        allow_redirects: bool = True,
    ) -> FakeResponse:
        path = url.removeprefix(API_URL)
        self.requests.append(Request(method, path, json, params, headers))
        return self.replies[(method, path)]


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    fake = FakeApi()
    for method in ("get", "post", "put", "delete"):

        def send(
            session: object,
            url: str,
            method: str = method,
            **kwargs: Any,  # noqa: ANN401
        ) -> FakeResponse:
            return fake.send(method, url, **kwargs)

        monkeypatch.setattr(f"aiohttp.ClientSession.{method}", send)
    return fake


@pytest_asyncio.fixture
async def client() -> AsyncIterator[Spond]:
    """A client that is already logged in."""
    async with Spond("USERNAME", "PASSWORD", access_token="TOKEN") as s:
        yield s


def fake_response(body: Any = None, status: int = 200) -> MagicMock:  # noqa: ANN401
    """Build what a mocked `aiohttp.ClientSession.get()` or similar returns."""
    response = MagicMock(status=status, ok=status < 400)
    response.json = AsyncMock(return_value=body)
    response.read = AsyncMock(return_value=body)
    response.text = AsyncMock(
        return_value=body if isinstance(body, str) else json.dumps(body, default=str)
    )
    request = MagicMock(response=response)
    request.__aenter__ = AsyncMock(return_value=response)
    request.__aexit__ = AsyncMock(return_value=False)
    return request


@pytest_asyncio.fixture
async def make_client() -> AsyncIterator[Callable[..., Spond]]:
    """Create clients with the given options, and close them after the test."""
    clients: list[Spond] = []

    def make(**options: Any) -> Spond:  # noqa: ANN401
        client = Spond(MOCK_USERNAME, MOCK_PASSWORD, **options)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.clientsession.close()


@pytest_asyncio.fixture
async def new_client(make_client: Callable[..., Spond]) -> Spond:
    """A client that has not logged in yet."""
    return make_client()


@pytest_asyncio.fixture
async def new_club_client() -> AsyncIterator[SpondClub]:
    """A Spond Club client that has not logged in yet."""
    club_client = SpondClub(MOCK_USERNAME, MOCK_PASSWORD)
    yield club_client
    await club_client.clientsession.close()
