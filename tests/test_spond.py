"""Test suite for Spond class."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from spond import AuthenticationError
from spond.base import _SpondBase
from spond.club import SpondClub
from spond.spond import Spond

if TYPE_CHECKING:
    from collections.abc import Callable

    from spond import JSONDict


MOCK_USERNAME, MOCK_PASSWORD = "MOCK_USERNAME", "MOCK_PASSWORD"
MOCK_TOKEN = "MOCK_TOKEN"
MOCK_PAYLOAD = {"accepted": "false", "declineMessage": "sick cannot make it"}


# Mock the `require_authentication` decorator to bypass authentication
def mock_require_authentication(func: Callable) -> Callable:
    async def wrapper(*args, **kwargs) -> Callable:
        return await func(*args, **kwargs)

    return wrapper


_SpondBase.require_authentication = mock_require_authentication(Spond.get_event)  # type: ignore[method-assign]


@pytest.fixture
def mock_token() -> str:
    return MOCK_TOKEN


@pytest.fixture
def mock_payload() -> JSONDict:
    return MOCK_PAYLOAD


class TestEventMethods:
    MOCK_EVENT: JSONDict = {
        "id": "ID1",
        "heading": "Event One",
    }

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__happy_path(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """`get_event()` fetches the singular `sponds/{uid}` endpoint
        (not the list endpoint with filters), so it is not constrained
        by `get_events()`'s default `max_events` cap or
        `include_scheduled=False` filter."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=self.MOCK_EVENT
        )

        event = await s.get_event("ID1")
        await s.clientsession.close()

        mock_get.assert_called_once_with(
            "https://api.spond.com/core/v1/sponds/ID1",
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
            params={"includeComments": "true"},
        )
        assert event == self.MOCK_EVENT

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__not_found_raises_keyerror(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """A 404 from the singular endpoint surfaces as KeyError."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 404

        with pytest.raises(KeyError):
            await s.get_event("UNKNOWN")

        await s.clientsession.close()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__api_error_raises_valueerror(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Other non-2xx responses surface as ValueError with the status."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 500
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Internal Server Error"
        )

        with pytest.raises(ValueError, match="500"):
            await s.get_event("ID1")

        await s.clientsession.close()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("uid", ["", None])
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__blank_id_raises_keyerror(
        self, mock_get: MagicMock, uid: str, mock_token: str
    ) -> None:
        """A blank `uid` would request the list endpoint `sponds/`, so it is
        rejected before any HTTP call."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        with pytest.raises(KeyError):
            await s.get_event(uid)

        await s.clientsession.close()
        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__logs_in_when_unauthenticated(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """`get_event()` as the first call on a fresh client logs in first."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)

        async def fake_login() -> None:
            s.token = mock_token

        s.login = AsyncMock(side_effect=fake_login)  # type: ignore[method-assign]
        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=self.MOCK_EVENT
        )

        await s.get_event("ID1")
        await s.clientsession.close()
        s.login.assert_awaited_once()
        assert (
            mock_get.call_args.kwargs["headers"]["Authorization"]
            == f"Bearer {mock_token}"
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__returns_api_response(
        self, mock_get: MagicMock, mock_post: MagicMock, mock_token: str
    ) -> None:
        """`update_event()` should return the POST response, not the cached
        events list (regression test for #239)."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        # Not consumed by `_get_entity()`, which now fetches events over HTTP.
        # Retained as the decoy for the `result is not s.events` assertion below.
        s.events = [{"id": "ID1", "heading": "Old"}]

        # `update_event()` reads the current event before POSTing the update,
        # and that read is an HTTP GET against the singular endpoint.
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value={"id": "ID1", "heading": "Old"}
        )

        api_response = {
            "id": "ID1",
            "heading": "New",
            "updated": "2026-05-14T13:00:00Z",
        }
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=api_response
        )

        result = await s.update_event(uid="ID1", updates={"heading": "New"})
        await s.clientsession.close()

        assert result == api_response
        # The cached events list should NOT be what we returned.
        assert result is not s.events

    @staticmethod
    async def _update_event_payload(
        event: JSONDict, updates: JSONDict, mock_get: MagicMock, mock_post: MagicMock
    ) -> JSONDict:
        """Run `update_event()` on `event` and return the payload it sends."""
        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=event
        )
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=event
        )
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = MOCK_TOKEN
        await s.update_event(event["id"], updates)
        await s.clientsession.close()
        return mock_post.call_args.kwargs["json"]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__ordinary_event_has_no_match_info(
        self, mock_get: MagicMock, mock_post: MagicMock
    ) -> None:
        event = {"id": "ID1", "heading": "Training", "matchEvent": False}

        payload = await self._update_event_payload(
            event, {"description": "New"}, mock_get, mock_post
        )

        assert payload["matchEvent"] is False
        assert payload["matchInfo"] is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("updates", "expected_opponent"),
        [
            ({"description": "New"}, "Them"),
            (
                {"matchInfo": {"teamName": "Us", "opponentName": "Others"}},
                "Others",
            ),
        ],
    )
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__match_info_is_kept_or_updated(
        self,
        mock_get: MagicMock,
        mock_post: MagicMock,
        updates: JSONDict,
        expected_opponent: str,
    ) -> None:
        event = {
            "id": "ID1",
            "matchEvent": True,
            "matchInfo": {"teamName": "Us", "opponentName": "Them"},
        }

        payload = await self._update_event_payload(event, updates, mock_get, mock_post)

        assert payload["matchEvent"] is True
        assert payload["matchInfo"]["opponentName"] == expected_opponent

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("key", "current", "new"),
        [
            ("description", "Old", ""),
            ("commentsDisabled", True, False),
            ("maxAccepted", 10, 0),
            ("attachments", [{"id": "A1"}], []),
        ],
    )
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__can_clear_a_field(
        self,
        mock_get: MagicMock,
        mock_post: MagicMock,
        key: str,
        current: object,
        new: object,
    ) -> None:
        event = {"id": "ID1", "heading": "Training", key: current}

        payload = await self._update_event_payload(
            event, {key: new}, mock_get, mock_post
        )

        assert payload[key] == new
        assert payload["heading"] == "Training"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__none_keeps_the_current_value(
        self, mock_get: MagicMock, mock_post: MagicMock
    ) -> None:
        event = {"id": "ID1", "heading": "Training", "description": "Old"}

        payload = await self._update_event_payload(
            event, {"heading": "New", "description": None}, mock_get, mock_post
        )

        assert payload["heading"] == "New"
        assert payload["description"] == "Old"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("updates", "message"),
        [
            ({"descripton": "Typo"}, "descripton"),
            ({"recipients": {"groupMembers": ["M1"]}}, "invite_to_event"),
        ],
    )
    @patch("aiohttp.ClientSession.post")
    async def test_update_event__unsupported_key_raises(
        self, mock_post: MagicMock, updates: JSONDict, message: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = MOCK_TOKEN

        with pytest.raises(ValueError, match=message):
            await s.update_event("ID1", updates)
        await s.clientsession.close()

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.put")
    async def test_change_response(
        self, mock_put: MagicMock, mock_payload: JSONDict, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_response_data = {
            "acceptedIds": ["PID1", "PID2"],
            "declinedIds": ["PID3"],
            "unansweredIds": [],
            "waitinglistIds": [],
            "unconfirmedIds": [],
            "declineMessages": {"PID3": "sick cannot make it"},
        }
        mock_put.return_value.__aenter__.return_value.status = 200
        mock_put.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=mock_response_data
        )

        response = await s.change_response(uid="ID1", user="PID3", payload=mock_payload)
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/responses/PID3"
        mock_put.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
            json=mock_payload,
        )
        assert response == mock_response_data

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_update_member(
        self, mock_put: MagicMock, mock_payload: JSONDict, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_response_data = {
            "createdTime": "2022-11-02T22:06:35Z",
            "email": "james@foo.com",
            "firstName": "James",
            "lastName": "Smith",
            "phoneNumber": "+1655552020",
        }
        mock_put.return_value.__aenter__.return_value.status = 200
        mock_put.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=mock_response_data
        )

        response = await s.update_member(group_id="GID1", member=mock_payload)
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/group/GID1/member"
        mock_put.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
            json=mock_payload,
        )
        assert response == mock_response_data

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_update_member__api_error_raises(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        mock_post.return_value.__aenter__.return_value.ok = False
        mock_post.return_value.__aenter__.return_value.status = 403
        mock_post.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await s.update_member(group_id="GID1", member={"id": "M1"})
        await s.clientsession.close()


class TestGroupMethods:
    @pytest.fixture
    def mock_groups(self) -> list[JSONDict]:
        """Mock a minimal list of groups."""
        return [
            {
                "id": "ID1",
                "name": "Group One",
            },
            {
                "id": "ID2",
                "name": "Group Two",
            },
        ]

    @pytest.mark.asyncio
    async def test_get_group__happy_path(
        self, mock_groups: list[JSONDict], mock_token: str
    ) -> None:
        """Test that a valid `id` returns the matching group."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.groups = mock_groups
        s.token = mock_token
        g = await s.get_group("ID2")
        await s.clientsession.close()

        assert g == {
            "id": "ID2",
            "name": "Group Two",
        }

    @pytest.mark.asyncio
    async def test_get_group__no_match_raises_exception(
        self, mock_groups: list[JSONDict], mock_token: str
    ) -> None:
        """Test that a non-matched `id` raises KeyError."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.groups = mock_groups
        s.token = mock_token

        with pytest.raises(KeyError):
            await s.get_group("ID3")

        await s.clientsession.close()

    @pytest.mark.asyncio
    async def test_get_group__blank_id_raises_exception(
        self, mock_groups: list[JSONDict], mock_token: str
    ) -> None:
        """Test that a blank `id` raises KeyError."""

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.groups = mock_groups
        s.token = mock_token

        with pytest.raises(KeyError):
            await s.get_group("")

        await s.clientsession.close()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_group__no_groups_available_raises_keyerror(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Spond returns an empty list for an account without groups."""
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(return_value=[])
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        with pytest.raises(KeyError):
            await s.get_group("ID1")
        await s.clientsession.close()

        await s.clientsession.close()


class TestSendMessage:
    """Tests for `Spond.send_message()` — covers the fixes in #238."""

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post", new_callable=AsyncMock)
    async def test_send_message__continues_chat_when_chat_id_given(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        """With `chat_id`, the call should route through `_continue_chat()`
        and properly await it (regression: the await was missing)."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        s._auth = "MOCK_CHAT_AUTH"
        s._chat_url = "https://chat.example.invalid"

        api_response = {"ok": True, "messageId": "MID1"}
        # _continue_chat does `r = await session.post(...)` (no `async with`),
        # so the post mock must be AsyncMock and r.json must be AsyncMock too.
        mock_post.return_value.json = AsyncMock(return_value=api_response)

        result = await s.send_message(text="hello", chat_id="CHAT1")
        await s.clientsession.close()

        assert result == api_response  # was a coroutine before the fix
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"] == {"chatId": "CHAT1", "text": "hello", "type": "TEXT"}

    @pytest.mark.asyncio
    async def test_send_message__missing_args_raises_valueerror(
        self, mock_token: str
    ) -> None:
        """Without `chat_id` and without both `user` and `group_uid`, the
        call should raise rather than silently return a sentinel dict."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        s._auth = "MOCK_CHAT_AUTH"
        s._chat_url = "https://chat.example.invalid"

        with pytest.raises(ValueError, match="chat_id"):
            await s.send_message(text="hello")

        with pytest.raises(ValueError, match="user and group_uid"):
            await s.send_message(text="hello", user="USER1")

        with pytest.raises(ValueError, match="user and group_uid"):
            await s.send_message(text="hello", group_uid="GROUP1")

        await s.clientsession.close()


class TestExportMethod:
    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export(self, mock_get: MagicMock, mock_token: str) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_binary = b"\x68\x65\x6c\x6c\x6f\x77\x6f\x72\x6c\x64"  # helloworld
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.read = AsyncMock(
            return_value=mock_binary
        )

        data = await s.get_event_attendance_xlsx(uid="ID1")
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/export"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
        )
        assert data == mock_binary

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export__api_error_raises(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 403
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await s.get_event_attendance_xlsx(uid="ID1")
        await s.clientsession.close()


class TestExportMembersMethod:
    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export_members(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_binary = b"\x68\x65\x6c\x6c\x6f\x77\x6f\x72\x6c\x64"  # helloworld
        mock_get.return_value.__aenter__.return_value.status = 200
        mock_get.return_value.__aenter__.return_value.read = AsyncMock(
            return_value=mock_binary
        )

        data = await s.get_members_xlsx(group_id="GID1")
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/group/GID1/exportMembers"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
        )
        assert data == mock_binary

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export_members__api_error_raises(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """A failed request must not be returned as spreadsheet data."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 403
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await s.get_members_xlsx(group_id="GID1")
        await s.clientsession.close()


class TestLineupMethods:
    MOCK_LINEUPS: list[JSONDict] = [
        {
            "id": "LID1",
            "spondId": "ID1",
            "name": "Starting line-up",
            "activityType": "football",
            "visibility": "HOSTS_AND_ADMINS_ONLY",
            "formationId": "FID1",
            "players": [
                {
                    "playerName": "Player One",
                    "membershipId": "MID1",
                    "x": 0.5,
                    "y": 0.9,
                },
                {
                    "playerName": "Player Two",
                    "membershipId": "MID2",
                    "x": 0.2,
                    "y": 0.72,
                },
            ],
            "substitutes": [{"playerName": "Player Three", "membershipId": "MID3"}],
        },
    ]

    MOCK_FORMATIONS: list[JSONDict] = [
        {
            "id": "FID1",
            "name": "4-4-2",
            "teamSize": 11,
            "positions": [
                {"name": "lineup_football_goalkeeper", "x": 0.5, "y": 0.9},
                {"name": "lineup_football_left_back", "x": 0.2, "y": 0.72},
            ],
        },
    ]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_lineups__happy_path(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that get_lineups returns the event's line-ups."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=self.MOCK_LINEUPS
        )

        lineups = await s.get_lineups(uid="ID1")
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/lineups"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
        )
        assert lineups == self.MOCK_LINEUPS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_lineups__no_lineup_set(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that an event with no line-up returns an empty list."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(return_value=[])

        lineups = await s.get_lineups(uid="ID1")
        await s.clientsession.close()

        assert lineups == []

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_formations__happy_path(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that get_formations returns and caches the formation catalogue."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=self.MOCK_FORMATIONS
        )

        formations = await s.get_formations()
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/lineups/formations"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
        )
        assert formations == self.MOCK_FORMATIONS
        assert s.formations == self.MOCK_FORMATIONS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_lineups__api_error_raises(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 403
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await s.get_lineups(uid="ID1")
        await s.clientsession.close()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_formations__api_error_raises(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 403
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await s.get_formations()
        await s.clientsession.close()
        assert s.formations is None


class TestPostMethods:
    MOCK_POSTS: list[JSONDict] = [
        {
            "id": "POST1",
            "type": "PLAIN",
            "groupId": "GID1",
            "title": "Post One",
            "body": "Body of post one",
            "timestamp": "2026-03-03T19:20:00.270Z",
            "comments": [],
        },
        {
            "id": "POST2",
            "type": "PLAIN",
            "groupId": "GID2",
            "title": "Post Two",
            "body": "Body of post two",
            "timestamp": "2026-02-20T19:21:20.447Z",
            "comments": [{"id": "C1", "text": "A comment"}],
        },
    ]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__happy_path(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that get_posts returns posts from the API."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=self.MOCK_POSTS
        )

        posts = await s.get_posts()
        await s.clientsession.close()

        mock_url = "https://api.spond.com/core/v1/posts/"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
            params={
                "type": "PLAIN",
                "max": "20",
                "includeComments": "true",
            },
        )
        assert posts == self.MOCK_POSTS
        assert s.posts == self.MOCK_POSTS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__with_group_id(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that group_id is passed as a query parameter."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=[self.MOCK_POSTS[0]]
        )

        posts = await s.get_posts(group_id="GID1")
        await s.clientsession.close()

        mock_get.assert_called_once_with(
            "https://api.spond.com/core/v1/posts/",
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
            params={
                "type": "PLAIN",
                "max": "20",
                "includeComments": "true",
                "groupId": "GID1",
            },
        )
        assert len(posts) == 1

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__custom_max(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that max_posts parameter is respected."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(return_value=[])

        await s.get_posts(max_posts=5)
        await s.clientsession.close()

        call_params = mock_get.call_args[1]["params"]
        assert call_params["max"] == "5"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__no_comments(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that include_comments=False is passed correctly."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = True
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(return_value=[])

        await s.get_posts(include_comments=False)
        await s.clientsession.close()

        call_params = mock_get.call_args[1]["params"]
        assert call_params["includeComments"] == "false"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__api_error_raises(
        self, mock_get: MagicMock, mock_token: str
    ) -> None:
        """Test that a failed API response raises ValueError."""
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        mock_get.return_value.__aenter__.return_value.ok = False
        mock_get.return_value.__aenter__.return_value.status = 401
        mock_get.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Unauthorized"
        )

        with pytest.raises(ValueError, match="401"):
            await s.get_posts()

        await s.clientsession.close()


class TestCreateMethods:
    MOCK_HEADERS = {
        "content-type": "application/json",
        "Authorization": f"Bearer {MOCK_TOKEN}",
    }

    @staticmethod
    def _mock_post_response(
        mock_post: MagicMock, response: JSONDict, ok: bool = True
    ) -> None:
        mock_post.return_value.__aenter__.return_value.ok = ok
        mock_post.return_value.__aenter__.return_value.status = 200 if ok else 400
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=response
        )
        mock_post.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Bad request"
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_post__happy_path(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        self._mock_post_response(mock_post, {"id": "POST1"})

        result = await s.create_post("GID1", "Title", "Body")
        await s.clientsession.close()

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/posts",
            json={
                "type": "PLAIN",
                "groupId": "GID1",
                "visibility": "ALL",
                "commentsDisabled": False,
                "attachments": [],
                "title": "Title",
                "body": "Body",
                "media": [],
            },
            headers=self.MOCK_HEADERS,
        )
        assert result == {"id": "POST1"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_post__api_error_raises(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        self._mock_post_response(mock_post, {}, ok=False)

        with pytest.raises(ValueError, match="400"):
            await s.create_post("GID1", "Title", "Body")
        await s.clientsession.close()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_post_comment__happy_path(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        self._mock_post_response(mock_post, {"id": "C1", "text": "Hi"})

        result = await s.create_post_comment("POST1", "Hi")
        await s.clientsession.close()

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/posts/POST1/comments",
            json={"text": "Hi", "notifications": {"mentions": []}},
            headers=self.MOCK_HEADERS,
        )
        assert result == {"id": "C1", "text": "Hi"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__invites_nobody_by_default(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        s.profile = {"id": "PROFILE1"}
        self._mock_post_response(mock_post, {"id": "EVENT1"})

        start = datetime(2026, 11, 16, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        result = await s.create_event("GID1", "Training", start)
        await s.clientsession.close()

        payload = mock_post.call_args.kwargs["json"]
        assert mock_post.call_args.args == ("https://api.spond.com/core/v1/sponds",)
        assert payload["heading"] == "Training"
        assert payload["startTimestamp"] == "2026-11-16T15:00:00.000Z"
        assert payload["openEnded"] is True
        assert "endTimestamp" not in payload
        assert payload["owners"] == [{"id": "PROFILE1"}]
        assert payload["recipients"] == {
            "groupMembers": [],
            "group": {"id": "GID1"},
        }
        assert result == {"id": "EVENT1"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__invite_all_uses_fresh_member_list(
        self, mock_post: MagicMock, mock_get: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        s.profile = {"id": "PROFILE1"}
        s.groups = [{"id": "GID1", "members": [{"id": "M1"}]}]
        mock_get.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=[{"id": "GID1", "members": [{"id": "M1"}, {"id": "M2"}]}]
        )
        self._mock_post_response(mock_post, {"id": "EVENT1"})

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        await s.create_event("GID1", "Training", start, invite_all=True)
        await s.clientsession.close()

        payload = mock_post.call_args.kwargs["json"]
        assert payload["recipients"]["groupMembers"] == ["M1", "M2"]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__member_ids_with_invite_all_raises(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        with pytest.raises(ValueError, match="not both"):
            await s.create_event(
                "GID1", "Training", start, member_ids=["M1"], invite_all=True
            )
        await s.clientsession.close()
        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__with_end_and_selected_members(
        self, mock_post: MagicMock, mock_token: str
    ) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        s.profile = {"id": "PROFILE1"}
        self._mock_post_response(mock_post, {"id": "EVENT1"})

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        end = datetime(2026, 11, 16, 16, 30, tzinfo=UTC)
        await s.create_event("GID1", "Training", start, end=end, member_ids=["M2"])
        await s.clientsession.close()

        payload = mock_post.call_args.kwargs["json"]
        assert payload["openEnded"] is False
        assert payload["endTimestamp"] == "2026-11-16T16:30:00.000Z"
        assert payload["recipients"]["groupMembers"] == ["M2"]

    @pytest.mark.asyncio
    async def test_create_event__naive_datetime_raises(self, mock_token: str) -> None:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token

        with pytest.raises(ValueError, match="timezone-aware"):
            await s.create_event("GID1", "Training", datetime(2026, 11, 16, 15, 0))
        await s.clientsession.close()


class TestInviteToEvent:
    @pytest.fixture
    def mock_event(self) -> JSONDict:
        """An event in a group of four, where M1 and M2 are already invited."""
        return {
            "id": "EVENT1",
            "recipients": {
                "group": {
                    "id": "GID1",
                    "members": [{"id": "M1"}, {"id": "M2"}, {"id": "M3"}, {"id": "M4"}],
                    "subGroups": [{"id": "SUB1", "name": "Subgroup"}],
                },
                "profiles": [{"id": "PROFILE9"}],
            },
            "responses": {
                "acceptedIds": ["M1"],
                "declinedIds": [],
                "unansweredIds": ["M2", "PROFILE9"],
                "waitinglistIds": [],
                "unconfirmedIds": [],
                "declineMessages": {},
            },
        }

    @pytest_asyncio.fixture
    async def client(
        self,
        mock_event: JSONDict,
        mock_token: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> Spond:
        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        s.token = mock_token
        monkeypatch.setattr(s, "get_event", AsyncMock(return_value=mock_event))
        return s

    @staticmethod
    def _mock_ok(mock_post: MagicMock) -> None:
        mock_post.return_value.__aenter__.return_value.ok = True
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value={"id": "EVENT1"}
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__keeps_current_invitees(
        self, mock_post: MagicMock, client: Spond, mock_token: str
    ) -> None:
        self._mock_ok(mock_post)

        result = await client.invite_to_event("EVENT1", member_ids=["M2", "M3"])
        await client.clientsession.close()

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/sponds/EVENT1/recipients",
            json={
                "profiles": [{"id": "PROFILE9"}],
                "group": {"id": "GID1", "subGroups": [{"id": "SUB1"}]},
                "groupMembers": ["M1", "M2", "M3"],
            },
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {mock_token}",
            },
        )
        assert result == {"id": "EVENT1"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__invite_all(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        self._mock_ok(mock_post)

        await client.invite_to_event("EVENT1", invite_all=True)
        await client.clientsession.close()

        payload = mock_post.call_args.kwargs["json"]
        assert payload["groupMembers"] == ["M1", "M2", "M3", "M4"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("member_ids", "invite_all"), [(None, False), (["M3"], True)]
    )
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__requires_exactly_one_choice(
        self,
        mock_post: MagicMock,
        client: Spond,
        member_ids: list[str] | None,
        invite_all: bool,
    ) -> None:
        with pytest.raises(ValueError, match="either"):
            await client.invite_to_event("EVENT1", member_ids, invite_all)
        await client.clientsession.close()

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__unknown_member_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        with pytest.raises(ValueError, match="UNKNOWN"):
            await client.invite_to_event("EVENT1", member_ids=["M3", "UNKNOWN"])
        await client.clientsession.close()

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__api_error_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value.__aenter__.return_value.ok = False
        mock_post.return_value.__aenter__.return_value.status = 403
        mock_post.return_value.__aenter__.return_value.text = AsyncMock(
            return_value="Forbidden"
        )

        with pytest.raises(ValueError, match="403"):
            await client.invite_to_event("EVENT1", member_ids=["M3"])
        await client.clientsession.close()


class TestLogin:
    @pytest.mark.parametrize(
        ("login_result", "expected"),
        [
            (
                {"accessToken": {"token": "ABC", "expiration": "2026-05-14T12:00:00Z"}},
                "ABC",
            ),
        ],
    )
    def test_extract_access_token__happy_path(
        self, login_result: JSONDict, expected: str
    ) -> None:
        assert _SpondBase._extract_access_token(login_result) == expected

    @pytest.mark.parametrize(
        "login_result",
        [
            {"error": "Invalid credentials"},
            {"accessToken": None},
            {"accessToken": {}},
            {"accessToken": {"token": ""}},
            {"accessToken": {"token": None}},
        ],
    )
    def test_extract_access_token__bad_shape_raises(
        self, login_result: JSONDict
    ) -> None:
        with pytest.raises(AuthenticationError):
            _SpondBase._extract_access_token(login_result)

    def test_extract_access_token__error_message_drops_sensitive_fields(
        self,
    ) -> None:
        """The exception message must not leak unwhitelisted fields from the
        login response (e.g. a 2FA challenge `token` or `phoneNumber`)."""
        login_result = {
            "token": "TWO_FA_CHALLENGE_TOKEN_VALUE",
            "phoneNumber": "****12",
            "errorKey": "twoFactorRequired",
        }
        with pytest.raises(AuthenticationError) as exc_info:
            _SpondBase._extract_access_token(login_result)

        message = str(exc_info.value)
        assert "TWO_FA_CHALLENGE_TOKEN_VALUE" not in message
        assert "phoneNumber" not in message
        assert "twoFactorRequired" in message  # whitelisted field surfaces

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__happy_path(self, mock_post: MagicMock) -> None:
        mock_response = {
            "accessToken": {"token": "ABC", "expiration": "2026-05-14T12:00:00Z"},
            "refreshToken": {"token": "REF", "expiration": "2026-08-11T12:00:00Z"},
            "passwordToken": {"token": "PWD", "expiration": "2026-05-13T13:00:00Z"},
        }
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value=mock_response
        )

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        await s.login()
        await s.clientsession.close()

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/auth2/login",
            json={"email": MOCK_USERNAME, "password": MOCK_PASSWORD},
        )
        assert s.token == "ABC"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__error_response_raises(self, mock_post: MagicMock) -> None:
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value={"error": "Invalid credentials"}
        )

        s = Spond(MOCK_USERNAME, MOCK_PASSWORD)
        with pytest.raises(AuthenticationError):
            await s.login()

        await s.clientsession.close()
        assert s.token is None


class TestClubLogin:
    """The club API has its own login, separate from the core API's."""

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__happy_path(self, mock_post: MagicMock) -> None:
        mock_post.return_value.__aenter__.return_value.json = AsyncMock(
            return_value={"loginToken": "CLUB"}
        )

        sc = SpondClub(MOCK_USERNAME, MOCK_PASSWORD)
        await sc.login()
        await sc.clientsession.close()

        mock_post.assert_called_once_with(
            "https://api.spond.com/club/v1/login",
            json={"email": MOCK_USERNAME, "password": MOCK_PASSWORD},
        )
        assert sc.token == "CLUB"

    @pytest.mark.parametrize(
        "login_result",
        [
            {"error": "Invalid credentials"},
            {"loginToken": ""},
            {"loginToken": None},
        ],
    )
    def test_extract_access_token__bad_shape_raises(
        self, login_result: JSONDict
    ) -> None:
        with pytest.raises(AuthenticationError):
            SpondClub._extract_access_token(login_result)

    def test_extract_access_token__error_message_drops_sensitive_fields(
        self,
    ) -> None:
        login_result = {
            "token": "TWO_FA_CHALLENGE_TOKEN_VALUE",
            "errorKey": "twoFactorRequired",
        }
        with pytest.raises(AuthenticationError) as exc_info:
            SpondClub._extract_access_token(login_result)

        message = str(exc_info.value)
        assert "TWO_FA_CHALLENGE_TOKEN_VALUE" not in message
        assert "twoFactorRequired" in message


class TestRequireAuthenticationDecorator:
    """The `require_authentication` decorator must preserve the wrapped
    method's metadata (signature, docstring, name) so `inspect`-based
    tools — pdoc, IDE help, tab completion — see the real method
    rather than the wrapper's `(*args, **kwargs)` shim.
    """

    def test_decorator_preserves_signature(self) -> None:
        """Decorated methods must expose their real parameter list."""
        import inspect

        # `get_posts` is decorated and has a distinctive signature
        params = list(inspect.signature(Spond.get_posts).parameters)
        assert params == ["self", "group_id", "max_posts", "include_comments"]

    def test_decorator_preserves_docstring(self) -> None:
        """Decorated methods must expose their own docstring, not the
        wrapper's."""
        import inspect

        doc = inspect.getdoc(Spond.get_profile) or ""
        # Wrapper docstring would start with 'Decorator that...' if leaked.
        assert "Retrieve the authenticated user's profile." in doc

    def test_decorator_preserves_name(self) -> None:
        """`__name__` must be the method's, not 'wrapper'."""
        assert Spond.get_events.__name__ == "get_events"
