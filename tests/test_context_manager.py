"""Tests for `async with` on the clients."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from spond.club import SpondClub
from spond.spond import Spond

if TYPE_CHECKING:
    from spond import TwoFactorRequired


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


@pytest.mark.asyncio
async def test_login_waiting_for_a_code_is_stopped() -> None:
    waiting = asyncio.Event()
    stopped = asyncio.Event()

    async def wait_for_code(challenge: TwoFactorRequired) -> str:
        waiting.set()
        try:
            await asyncio.sleep(60)
        finally:
            stopped.set()
        return "123456"

    async def log_in() -> None:
        async with Spond("USERNAME", "PASSWORD", two_factor_code=wait_for_code) as s:
            s.resume_challenge("TOKEN", "+47 *** 12")
            await s.login()

    caller = asyncio.create_task(log_in())
    await asyncio.wait_for(waiting.wait(), timeout=1)
    caller.cancel()

    with pytest.raises(asyncio.CancelledError):
        await caller
    assert stopped.is_set()
