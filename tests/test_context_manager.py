"""Tests for `async with` on the clients."""

from __future__ import annotations

import pytest

from spond.club import SpondClub
from spond.spond import Spond


@pytest.mark.asyncio
@pytest.mark.parametrize("client_class", [Spond, SpondClub])
async def test_session_is_closed_after_the_block(
    client_class: type[Spond] | type[SpondClub],
) -> None:
    async with client_class("USERNAME", "PASSWORD") as client:
        assert isinstance(client, client_class)
        assert not client.clientsession.closed

    assert client.clientsession.closed


@pytest.mark.asyncio
async def test_session_is_closed_when_the_block_raises() -> None:
    client = Spond("USERNAME", "PASSWORD")

    with pytest.raises(RuntimeError, match="from the block"):
        async with client:
            raise RuntimeError("from the block")

    assert client.clientsession.closed


@pytest.mark.asyncio
async def test_session_can_be_closed_inside_the_block() -> None:
    async with Spond("USERNAME", "PASSWORD") as client:
        await client.clientsession.close()

    assert client.clientsession.closed
