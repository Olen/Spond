"""Fixtures and helpers shared by the tests."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import pytest_asyncio

from spond.club import SpondClub
from spond.spond import Spond

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

MOCK_USERNAME, MOCK_PASSWORD = "MOCK_USERNAME", "MOCK_PASSWORD"
MOCK_TOKEN = "MOCK_TOKEN"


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
async def client(make_client: Callable[..., Spond]) -> Spond:
    """A client that is already logged in."""
    return make_client(access_token=MOCK_TOKEN)


@pytest_asyncio.fixture
async def new_club_client() -> AsyncIterator[SpondClub]:
    """A Spond Club client that has not logged in yet."""
    club_client = SpondClub(MOCK_USERNAME, MOCK_PASSWORD)
    yield club_client
    await club_client.clientsession.close()
