"""Tests for how arguments are sent to Spond."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from spond.spond import Spond

    from .conftest import FakeApi

NORWAY = timezone(timedelta(hours=1))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "api_name"),
    [
        ("min_start", "minStartTimestamp"),
        ("max_start", "maxStartTimestamp"),
        ("min_end", "minEndTimestamp"),
        ("max_end", "maxEndTimestamp"),
    ],
)
async def test_get_events__uses_time_and_time_zone(
    name: str, api_name: str, api: FakeApi, client: Spond
) -> None:
    api.reply("get", "sponds/", [])

    time = datetime(2027, 1, 20, 0, 30, tzinfo=NORWAY)
    await client.get_events(**{name: time})  # type: ignore[arg-type]

    assert api.requests[0].params is not None
    assert api.requests[0].params[api_name] == "2027-01-19T23:30:00.000Z"


@pytest.mark.asyncio
async def test_get_events__time_without_time_zone_raises(
    api: FakeApi, client: Spond
) -> None:
    with pytest.raises(ValueError, match="`min_start` must be a timezone-aware"):
        await client.get_events(min_start=datetime(2027, 1, 20))

    assert api.requests == []


@pytest.mark.asyncio
async def test_url__escapes_ids(client: Spond) -> None:
    url = client._url("sponds", "../groups?x=1")

    assert url == "https://api.spond.com/core/v1/sponds/..%2Fgroups%3Fx%3D1"


@pytest.mark.asyncio
@pytest.mark.parametrize("uid", ["", ".", ".."])
async def test_url__rejects_ids_that_change_the_address(
    uid: str, client: Spond
) -> None:
    with pytest.raises(ValueError, match="not a valid id"):
        client._url("sponds", uid)
