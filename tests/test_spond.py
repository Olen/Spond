"""Test suite for Spond class."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta, timezone
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from yarl import URL

from spond import (
    AuthenticationError,
    LoginAttemptsExceeded,
    SpondAPIError,
    TwoFactorRequired,
)
from spond.base import _SpondBase
from spond.club import SpondClub
from spond.spond import Spond

from .conftest import MOCK_PASSWORD, MOCK_TOKEN, MOCK_USERNAME, fake_response

if TYPE_CHECKING:
    from collections.abc import Callable

    from spond import JSONDict


MOCK_PAYLOAD = {"accepted": "false", "declineMessage": "sick cannot make it"}


class TestEventMethods:
    MOCK_EVENT: JSONDict = {
        "id": "ID1",
        "heading": "Event One",
    }

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__happy_path(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """`get_event()` fetches the singular `sponds/{uid}` endpoint
        (not the list endpoint with filters), so it is not constrained
        by `get_events()`'s default `max_events` cap or
        `include_scheduled=False` filter."""

        mock_get.return_value = fake_response(self.MOCK_EVENT)

        event = await client.get_event("ID1")

        mock_get.assert_called_once_with(
            "https://api.spond.com/core/v1/sponds/ID1",
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
            params={"includeComments": "true"},
        )
        assert event == self.MOCK_EVENT

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__not_found_raises_keyerror(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """A 404 from the singular endpoint surfaces as KeyError."""

        mock_get.return_value = fake_response(status=404)

        with pytest.raises(KeyError):
            await client.get_event("UNKNOWN")

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__api_error_raises_valueerror(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Other non-2xx responses surface as ValueError with the status."""

        mock_get.return_value = fake_response("Internal Server Error", status=500)

        with pytest.raises(SpondAPIError, match="500"):
            await client.get_event("ID1")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("uid", ["", None])
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__blank_id_raises_keyerror(
        self, mock_get: MagicMock, uid: str, client: Spond
    ) -> None:
        """A blank `uid` would request the list endpoint `sponds/`, so it is
        rejected before any HTTP call."""

        with pytest.raises(KeyError):
            await client.get_event(uid)

        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_event__logs_in_when_unauthenticated(
        self, mock_get: MagicMock, new_client: Spond
    ) -> None:
        """`get_event()` as the first call on a fresh client logs in first."""

        async def fake_login() -> None:
            new_client.token = MOCK_TOKEN

        new_client.login = AsyncMock(side_effect=fake_login)  # type: ignore[method-assign]
        mock_get.return_value = fake_response(self.MOCK_EVENT)

        await new_client.get_event("ID1")
        new_client.login.assert_awaited_once()
        assert (
            mock_get.call_args.kwargs["headers"]["Authorization"]
            == f"Bearer {MOCK_TOKEN}"
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__returns_api_response(
        self, mock_get: MagicMock, mock_post: MagicMock, client: Spond
    ) -> None:
        """`update_event()` should return the POST response, not the cached
        events list (regression test for #239)."""
        # Not used by `get_event()`, which fetches the event over HTTP.
        # Retained as the decoy for the `result is not client.events` assertion below.
        client.events = [{"id": "ID1", "heading": "Old"}]

        # `update_event()` reads the current event before POSTing the update,
        # and that read is an HTTP GET against the singular endpoint.
        mock_get.return_value = fake_response({"id": "ID1", "heading": "Old"})

        api_response = {
            "id": "ID1",
            "heading": "New",
            "updated": "2026-05-14T13:00:00Z",
        }
        mock_post.return_value = fake_response(api_response)

        result = await client.update_event(uid="ID1", updates={"heading": "New"})

        assert result == api_response
        # The cached events list should NOT be what we returned.
        assert result is not client.events

    @staticmethod
    async def _update_event_payload(
        client: Spond,
        event: JSONDict,
        updates: JSONDict,
        mock_get: MagicMock,
        mock_post: MagicMock,
    ) -> JSONDict:
        """Run `update_event()` on `event` and return the payload it sends."""
        mock_get.return_value = fake_response(event)
        mock_post.return_value = fake_response(event)
        await client.update_event(event["id"], updates)
        return mock_post.call_args.kwargs["json"]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__ordinary_event_has_no_match_info(
        self, mock_get: MagicMock, mock_post: MagicMock, client: Spond
    ) -> None:
        event = {"id": "ID1", "heading": "Training", "matchEvent": False}

        payload = await self._update_event_payload(
            client, event, {"description": "New"}, mock_get, mock_post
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
        client: Spond,
    ) -> None:
        event = {
            "id": "ID1",
            "matchEvent": True,
            "matchInfo": {"teamName": "Us", "opponentName": "Them"},
        }

        payload = await self._update_event_payload(
            client, event, updates, mock_get, mock_post
        )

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
        client: Spond,
    ) -> None:
        event = {"id": "ID1", "heading": "Training", key: current}

        payload = await self._update_event_payload(
            client, event, {key: new}, mock_get, mock_post
        )

        assert payload[key] == new
        assert payload["heading"] == "Training"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_update_event__none_keeps_the_current_value(
        self, mock_get: MagicMock, mock_post: MagicMock, client: Spond
    ) -> None:
        event = {"id": "ID1", "heading": "Training", "description": "Old"}

        payload = await self._update_event_payload(
            client, event, {"heading": "New", "description": None}, mock_get, mock_post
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
        self, mock_post: MagicMock, updates: JSONDict, message: str, new_client: Spond
    ) -> None:
        new_client.token = MOCK_TOKEN

        with pytest.raises(ValueError, match=message):
            await new_client.update_event("ID1", updates)

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.put")
    async def test_change_response(self, mock_put: MagicMock, client: Spond) -> None:

        mock_response_data = {
            "acceptedIds": ["PID1", "PID2"],
            "declinedIds": ["PID3"],
            "unansweredIds": [],
            "waitinglistIds": [],
            "unconfirmedIds": [],
            "declineMessages": {"PID3": "sick cannot make it"},
        }
        mock_put.return_value = fake_response(mock_response_data)

        response = await client.change_response(
            uid="ID1", user="PID3", payload=MOCK_PAYLOAD
        )

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/responses/PID3"
        mock_put.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
            json=MOCK_PAYLOAD,
        )
        assert response == mock_response_data

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_update_member(self, mock_put: MagicMock, client: Spond) -> None:

        mock_response_data = {
            "createdTime": "2022-11-02T22:06:35Z",
            "email": "james@foo.com",
            "firstName": "James",
            "lastName": "Smith",
            "phoneNumber": "+1655552020",
        }
        mock_put.return_value = fake_response(mock_response_data)

        response = await client.update_member(group_id="GID1", member=MOCK_PAYLOAD)

        mock_url = "https://api.spond.com/core/v1/group/GID1/member"
        mock_put.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
            json=MOCK_PAYLOAD,
        )
        assert response == mock_response_data

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_update_member__api_error_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.update_member(group_id="GID1", member={"id": "M1"})


class TestEventDateFilters:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "value",
        [
            date(2026, 11, 16),
            datetime(2026, 11, 16, 15, 30),
            datetime(2026, 11, 16, 15, 30, tzinfo=UTC),
            datetime(2026, 11, 16, 1, tzinfo=timezone(timedelta(hours=5))),
        ],
    )
    async def test_get_events__only_uses_the_date(
        self, value: date, client: Spond
    ) -> None:
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value = fake_response([])
            await client.get_events(
                min_start=value, max_start=value, min_end=value, max_end=value
            )

        params = mock_get.call_args.kwargs["params"]
        assert params["minStartTimestamp"] == "2026-11-16T00:00:00.000Z"
        assert params["maxStartTimestamp"] == "2026-11-16T00:00:00.000Z"
        assert params["minEndTimestamp"] == "2026-11-16T00:00:00.000Z"
        assert params["maxEndTimestamp"] == "2026-11-16T00:00:00.000Z"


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
        self, mock_groups: list[JSONDict], client: Spond
    ) -> None:
        """Test that a valid `id` returns the matching group."""

        client.groups = mock_groups
        g = await client.get_group("ID2")

        assert g == {
            "id": "ID2",
            "name": "Group Two",
        }

    @pytest.mark.asyncio
    async def test_get_group__no_match_raises_exception(
        self, mock_groups: list[JSONDict], client: Spond
    ) -> None:
        """Test that a non-matched `id` raises KeyError."""

        client.groups = mock_groups

        with pytest.raises(KeyError):
            await client.get_group("ID3")

    @pytest.mark.asyncio
    async def test_get_group__blank_id_raises_exception(
        self, mock_groups: list[JSONDict], client: Spond
    ) -> None:
        """Test that a blank `id` raises KeyError."""

        client.groups = mock_groups

        with pytest.raises(KeyError):
            await client.get_group("")

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_group__no_groups_available_raises_keyerror(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Spond returns an empty list for an account without groups."""
        mock_get.return_value = fake_response([])

        with pytest.raises(KeyError):
            await client.get_group("ID1")


class TestSendMessage:
    """Tests for `Spond.send_message()` — covers the fixes in #238."""

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_send_message__continues_chat_when_chat_id_given(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        """With `chat_id`, the message is sent to that chat."""
        client._auth = "MOCK_CHAT_AUTH"
        client._chat_url = "https://chat.example.invalid"

        api_response = {"ok": True, "messageId": "MID1"}
        mock_post.return_value = fake_response(api_response)

        result = await client.send_message(text="hello", chat_id="CHAT1")

        assert result == api_response
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"] == {"chatId": "CHAT1", "text": "hello", "type": "TEXT"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_send_message__logs_in_to_the_chat_server_once(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response(
            {
                "url": "https://chat.example.invalid",
                "auth": "MOCK_CHAT_AUTH",
            }
        )

        await client.send_message(text="first", chat_id="CHAT1")
        await client.send_message(text="second", chat_id="CHAT1")

        assert [call.args[0] for call in mock_post.call_args_list] == [
            "https://api.spond.com/core/v1/chat",
            "https://chat.example.invalid/messages",
            "https://chat.example.invalid/messages",
        ]
        chat_headers = [call.kwargs["headers"] for call in mock_post.call_args_list[1:]]
        assert chat_headers == [{"auth": "MOCK_CHAT_AUTH"}] * 2

    @pytest.mark.asyncio
    async def test_send_message__missing_args_raises_valueerror(
        self, client: Spond
    ) -> None:
        """Without `chat_id` and without both `user` and `group_uid`, the
        call should raise rather than silently return a sentinel dict."""
        client._auth = "MOCK_CHAT_AUTH"
        client._chat_url = "https://chat.example.invalid"

        with pytest.raises(ValueError, match="chat_id"):
            await client.send_message(text="hello")

        with pytest.raises(ValueError, match="user and group_uid"):
            await client.send_message(text="hello", user="USER1")

        with pytest.raises(ValueError, match="user and group_uid"):
            await client.send_message(text="hello", group_uid="GROUP1")


class TestExportMethod:
    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export(self, mock_get: MagicMock, client: Spond) -> None:

        mock_binary = b"\x68\x65\x6c\x6c\x6f\x77\x6f\x72\x6c\x64"  # helloworld
        mock_get.return_value = fake_response(mock_binary)

        data = await client.get_event_attendance_xlsx(uid="ID1")

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/export"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
        )
        assert data == mock_binary

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export__api_error_raises(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        mock_get.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.get_event_attendance_xlsx(uid="ID1")


class TestExportMembersMethod:
    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export_members(self, mock_get: MagicMock, client: Spond) -> None:

        mock_binary = b"\x68\x65\x6c\x6c\x6f\x77\x6f\x72\x6c\x64"  # helloworld
        mock_get.return_value = fake_response(mock_binary)

        data = await client.get_members_xlsx(group_id="GID1")

        mock_url = "https://api.spond.com/core/v1/group/GID1/exportMembers"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
        )
        assert data == mock_binary

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_export_members__api_error_raises(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """A failed request must not be returned as spreadsheet data."""

        mock_get.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.get_members_xlsx(group_id="GID1")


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
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that get_lineups returns the event's line-ups."""

        mock_get.return_value = fake_response(self.MOCK_LINEUPS)

        lineups = await client.get_lineups(uid="ID1")

        mock_url = "https://api.spond.com/core/v1/sponds/ID1/lineups"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
        )
        assert lineups == self.MOCK_LINEUPS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_lineups__no_lineup_set(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that an event with no line-up returns an empty list."""

        mock_get.return_value = fake_response([])

        lineups = await client.get_lineups(uid="ID1")

        assert lineups == []

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_formations__happy_path(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that get_formations returns and caches the formation catalogue."""

        mock_get.return_value = fake_response(self.MOCK_FORMATIONS)

        formations = await client.get_formations()

        mock_url = "https://api.spond.com/core/v1/lineups/formations"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
        )
        assert formations == self.MOCK_FORMATIONS
        assert client.formations == self.MOCK_FORMATIONS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_lineups__api_error_raises(
        self, mock_get: MagicMock, client: Spond
    ) -> None:

        mock_get.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.get_lineups(uid="ID1")

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_formations__api_error_raises(
        self, mock_get: MagicMock, client: Spond
    ) -> None:

        mock_get.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.get_formations()
        assert client.formations is None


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
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that get_posts returns posts from the API."""

        mock_get.return_value = fake_response(self.MOCK_POSTS)

        posts = await client.get_posts()

        mock_url = "https://api.spond.com/core/v1/posts/"
        mock_get.assert_called_once_with(
            mock_url,
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
            params={
                "type": "PLAIN",
                "max": "20",
                "includeComments": "true",
            },
        )
        assert posts == self.MOCK_POSTS
        assert client.posts == self.MOCK_POSTS

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__with_group_id(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that group_id is passed as a query parameter."""

        mock_get.return_value = fake_response([self.MOCK_POSTS[0]])

        posts = await client.get_posts(group_id="GID1")

        mock_get.assert_called_once_with(
            "https://api.spond.com/core/v1/posts/",
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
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
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that max_posts parameter is respected."""

        mock_get.return_value = fake_response([])

        await client.get_posts(max_posts=5)

        call_params = mock_get.call_args[1]["params"]
        assert call_params["max"] == "5"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__no_comments(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that include_comments=False is passed correctly."""

        mock_get.return_value = fake_response([])

        await client.get_posts(include_comments=False)

        call_params = mock_get.call_args[1]["params"]
        assert call_params["includeComments"] == "false"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__older_posts(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        mock_get.return_value = fake_response([])

        await client.get_posts(
            max_timestamp=datetime.fromisoformat("2026-12-17T16:34:22.442+01:00"),
            prev_id="POST3",
        )

        params = mock_get.call_args.kwargs["params"]
        assert params["maxTimestamp"] == "2026-12-17T15:34:22.442Z"
        assert params["prevId"] == "POST3"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("max_timestamp", "prev_id", "message"),
        [
            (datetime(2026, 12, 17, 12, 0), None, "timezone-aware"),
            (None, "POST3", "needs `max_timestamp`"),
        ],
    )
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__invalid_paging_raises(
        self,
        mock_get: MagicMock,
        max_timestamp: datetime | None,
        prev_id: str | None,
        message: str,
        client: Spond,
    ) -> None:

        with pytest.raises(ValueError, match=message):
            await client.get_posts(max_timestamp=max_timestamp, prev_id=prev_id)

        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    async def test_get_posts__api_error_raises(
        self, mock_get: MagicMock, client: Spond
    ) -> None:
        """Test that a failed API response raises ValueError."""

        mock_get.return_value = fake_response("Unauthorized", status=401)

        with pytest.raises(SpondAPIError, match="401"):
            await client.get_posts()


class TestCreateMethods:
    MOCK_HEADERS = {
        "content-type": "application/json",
        "Authorization": f"Bearer {MOCK_TOKEN}",
    }

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_post__happy_path(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"id": "POST1"})

        result = await client.create_post("GID1", "Title", "Body")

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
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response("Bad request", status=400)

        with pytest.raises(SpondAPIError, match="400"):
            await client.create_post("GID1", "Title", "Body")

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_poll__happy_path(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"id": "POST1"})

        due = datetime(2027, 1, 20, 21, 0, tzinfo=timezone(timedelta(hours=1)))
        result = await client.create_poll(
            "GID1", "Which day?", ["Monday", "Friday"], due, multiple_choice=True
        )

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/posts",
            json={
                "type": "POLL",
                "groupId": "GID1",
                "commentsDisabled": False,
                "poll": {
                    "type": "TEXT",
                    "question": "Which day?",
                    "description": "",
                    "options": [{"text": "Monday"}, {"text": "Friday"}],
                    "dueBy": "2027-01-20T20:00:00.000Z",
                    "multipleChoice": True,
                    "hideVotes": False,
                },
            },
            headers=self.MOCK_HEADERS,
        )
        assert result == {"id": "POST1"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_poll__naive_deadline_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:

        with pytest.raises(ValueError, match="timezone-aware"):
            await client.create_poll(
                "GID1", "Which day?", ["Monday"], datetime(2027, 1, 20)
            )

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_post_comment__happy_path(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"id": "C1", "text": "Hi"})

        result = await client.create_post_comment("POST1", "Hi")

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/posts/POST1/comments",
            json={"text": "Hi", "notifications": {"mentions": []}},
            headers=self.MOCK_HEADERS,
        )
        assert result == {"id": "C1", "text": "Hi"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__invites_nobody_by_default(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        client.profile = {"id": "PROFILE1"}
        mock_post.return_value = fake_response({"id": "EVENT1"})

        start = datetime(2026, 11, 16, 16, 0, tzinfo=timezone(timedelta(hours=1)))
        result = await client.create_event("GID1", "Training", start)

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
        self, mock_post: MagicMock, mock_get: MagicMock, client: Spond
    ) -> None:
        client.profile = {"id": "PROFILE1"}
        client.groups = [{"id": "GID1", "members": [{"id": "M1"}]}]
        mock_get.return_value = fake_response(
            [{"id": "GID1", "members": [{"id": "M1"}, {"id": "M2"}]}]
        )
        mock_post.return_value = fake_response({"id": "EVENT1"})

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        await client.create_event("GID1", "Training", start, invite_all=True)

        payload = mock_post.call_args.kwargs["json"]
        assert payload["recipients"]["groupMembers"] == ["M1", "M2"]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__member_ids_with_invite_all_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        with pytest.raises(ValueError, match="not both"):
            await client.create_event(
                "GID1", "Training", start, member_ids=["M1"], invite_all=True
            )
        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_create_event__with_end_and_selected_members(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        client.profile = {"id": "PROFILE1"}
        mock_post.return_value = fake_response({"id": "EVENT1"})

        start = datetime(2026, 11, 16, 15, 0, tzinfo=UTC)
        end = datetime(2026, 11, 16, 16, 30, tzinfo=UTC)
        await client.create_event("GID1", "Training", start, end=end, member_ids=["M2"])

        payload = mock_post.call_args.kwargs["json"]
        assert payload["openEnded"] is False
        assert payload["endTimestamp"] == "2026-11-16T16:30:00.000Z"
        assert payload["recipients"]["groupMembers"] == ["M2"]

    @pytest.mark.asyncio
    async def test_create_event__naive_datetime_raises(self, client: Spond) -> None:

        with pytest.raises(ValueError, match="timezone-aware"):
            await client.create_event("GID1", "Training", datetime(2026, 11, 16, 15, 0))


class TestFailedRequests:
    """A failed request must raise, and not be returned or cached as data."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("method", "args"),
        [
            ("get_profile", []),
            ("get_groups", []),
            ("get_events", []),
            ("get_event", ["ID1"]),
            ("get_posts", []),
            ("get_messages", []),
            ("get_lineups", ["ID1"]),
            ("get_formations", []),
            ("get_event_attendance_xlsx", ["ID1"]),
            ("get_members_xlsx", ["GID1"]),
            ("send_message", ["Hi", None, None, "CHAT1"]),
            ("create_post", ["GID1", "Title", "Body"]),
            ("create_poll", ["GID1", "Q?", ["A"], datetime(2027, 1, 20, tzinfo=UTC)]),
            ("create_post_comment", ["POST1", "Hi"]),
            ("change_response", ["ID1", "M1", {"accepted": "true"}]),
            ("update_member", ["GID1", {"id": "M1"}]),
        ],
    )
    async def test_spond(
        self, method: str, args: list, monkeypatch: pytest.MonkeyPatch, client: Spond
    ) -> None:
        self._fail_all_requests(monkeypatch)

        with pytest.raises(SpondAPIError, match="401: Not authenticated"):
            await getattr(client, method)(*args)

        assert (
            client.groups
            is client.events
            is client.posts
            is client.messages
            is client.profile
            is None
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("method", "kwargs", "path"),
        [
            ("get_messages", {}, "/chats/"),
            ("send_message", {"text": "Hi", "chat_id": "CHAT1"}, "/messages"),
            (
                "send_message",
                {"text": "Hi", "user": "M1", "group_uid": "GID1"},
                "/messages",
            ),
        ],
    )
    async def test_chat_when_already_logged_in(
        self,
        method: str,
        kwargs: JSONDict,
        path: str,
        monkeypatch: pytest.MonkeyPatch,
        client: Spond,
    ) -> None:
        request = self._fail_all_requests(monkeypatch)
        client._auth = "MOCK_CHAT_AUTH"
        client._chat_url = "https://chat.example.invalid"
        client.groups = [
            {"id": "GID1", "members": [{"id": "M1", "profile": {"id": "PROFILE1"}}]}
        ]

        with pytest.raises(SpondAPIError, match="401: Not authenticated"):
            await getattr(client, method)(**kwargs)

        request.assert_called_once()
        assert request.call_args.args == (f"https://chat.example.invalid{path}",)
        assert request.call_args.kwargs["headers"] == {"auth": "MOCK_CHAT_AUTH"}

    @pytest.mark.asyncio
    async def test_update_event(
        self, monkeypatch: pytest.MonkeyPatch, client: Spond
    ) -> None:
        self._fail_all_requests(monkeypatch)
        event = AsyncMock(return_value={"id": "ID1"})
        monkeypatch.setattr(client, "get_event", event)

        with pytest.raises(SpondAPIError, match="401: Not authenticated"):
            await client.update_event("ID1", {"description": "New"})

    @pytest.mark.asyncio
    async def test_club_transactions(
        self, monkeypatch: pytest.MonkeyPatch, new_club_client: SpondClub
    ) -> None:
        self._fail_all_requests(monkeypatch)
        new_club_client.token = MOCK_TOKEN

        with pytest.raises(SpondAPIError, match="401: Not authenticated"):
            await new_club_client.get_transactions("CLUB1")

    @staticmethod
    def _fail_all_requests(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
        request = MagicMock(return_value=fake_response("Not authenticated", status=401))
        for http_method in ("get", "post", "put"):
            monkeypatch.setattr(f"aiohttp.ClientSession.{http_method}", request)
        return request


class TestIdsInUrls:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("method", "args", "path"),
        [
            ("get_event", ["../groups"], "sponds/..%2Fgroups"),
            ("get_event", ["ID1?max=1"], "sponds/ID1%3Fmax%3D1"),
            ("get_lineups", ["../groups"], "sponds/..%2Fgroups/lineups"),
            ("get_event_attendance_xlsx", ["ID1#"], "sponds/ID1%23/export"),
            ("get_members_xlsx", ["a/b"], "group/a%2Fb/exportMembers"),
        ],
    )
    async def test_ids_are_escaped(
        self, method: str, args: list[str], path: str, client: Spond
    ) -> None:
        with patch("aiohttp.ClientSession.get") as mock_get:
            mock_get.return_value = fake_response({})
            await getattr(client, method)(*args)

        assert mock_get.call_args.args == (f"https://api.spond.com/core/v1/{path}",)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("uid", "user"), [("ID1", ".."), ("..", "USER1"), ("ID1", "")]
    )
    async def test_ids_that_change_the_path_are_refused(
        self, uid: str, user: str, client: Spond
    ) -> None:
        with (
            patch("aiohttp.ClientSession.put") as mock_put,
            pytest.raises(ValueError, match="not a valid id"),
        ):
            await client.change_response(uid, user, {"accepted": "true"})

        mock_put.assert_not_called()

    def test_escaped_ids_stay_escaped_when_sent(self) -> None:
        """`aiohttp` parses the address with `yarl`, which must not undo it."""
        url = "https://api.spond.com/core/v1/sponds/..%2Fgroups"
        assert URL(url).raw_path == "/core/v1/sponds/..%2Fgroups"


class TestClubTransactions:
    CLUB_TRANSACTIONS: list[JSONDict] = [{"id": number} for number in range(60)]

    @pytest_asyncio.fixture
    async def club(
        self, monkeypatch: pytest.MonkeyPatch, new_club_client: SpondClub
    ) -> SpondClub:
        """A client for a club with 60 transactions, in pages of 25."""

        def get_page(url: str, headers: dict, params: dict | None) -> MagicMock:
            assert headers["X-Spond-Clubid"] == "CLUB1"
            skip = params["skip"] if params else 0
            return fake_response(self.CLUB_TRANSACTIONS[skip : skip + 25])

        monkeypatch.setattr(
            "aiohttp.ClientSession.get", MagicMock(side_effect=get_page)
        )
        new_club_client.token = MOCK_TOKEN
        return new_club_client

    @pytest.mark.asyncio
    async def test_gets_all_pages(self, club: SpondClub) -> None:
        assert await club.get_transactions("CLUB1") == self.CLUB_TRANSACTIONS

    @pytest.mark.asyncio
    async def test_second_call_has_no_duplicates(self, club: SpondClub) -> None:
        await club.get_transactions("CLUB1")

        assert await club.get_transactions("CLUB1") == self.CLUB_TRANSACTIONS
        assert club.transactions == self.CLUB_TRANSACTIONS

    @pytest.mark.asyncio
    async def test_max_items_and_skip(self, club: SpondClub) -> None:
        result = await club.get_transactions("CLUB1", skip=10, max_items=20)

        assert result == self.CLUB_TRANSACTIONS[10:35]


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
        client: Spond,
        mock_event: JSONDict,
        monkeypatch: pytest.MonkeyPatch,
    ) -> Spond:
        monkeypatch.setattr(client, "get_event", AsyncMock(return_value=mock_event))
        return client

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__keeps_current_invitees(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"id": "EVENT1"})

        result = await client.invite_to_event("EVENT1", member_ids=["M2", "M3"])

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/sponds/EVENT1/recipients",
            json={
                "profiles": [{"id": "PROFILE9"}],
                "group": {"id": "GID1", "subGroups": [{"id": "SUB1"}]},
                "groupMembers": ["M1", "M2", "M3"],
            },
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {MOCK_TOKEN}",
            },
        )
        assert result == {"id": "EVENT1"}

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__invite_all(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"id": "EVENT1"})

        await client.invite_to_event("EVENT1", invite_all=True)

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

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__unknown_member_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        with pytest.raises(ValueError, match="UNKNOWN"):
            await client.invite_to_event("EVENT1", member_ids=["M3", "UNKNOWN"])

        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_invite_to_event__api_error_raises(
        self, mock_post: MagicMock, client: Spond
    ) -> None:
        mock_post.return_value = fake_response("Forbidden", status=403)

        with pytest.raises(SpondAPIError, match="403"):
            await client.invite_to_event("EVENT1", member_ids=["M3"])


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
    async def test_login__happy_path(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_response = {
            "accessToken": {"token": "ABC", "expiration": "2026-05-14T12:00:00Z"},
            "refreshToken": {"token": "REF", "expiration": "2026-08-11T12:00:00Z"},
            "passwordToken": {"token": "PWD", "expiration": "2026-05-13T13:00:00Z"},
        }
        mock_post.return_value = fake_response(mock_response)

        await new_client.login()

        mock_post.assert_called_once_with(
            "https://api.spond.com/core/v1/auth2/login",
            json={"email": MOCK_USERNAME, "password": MOCK_PASSWORD},
            allow_redirects=False,
        )
        assert new_client.token == "ABC"
        assert new_client.token_expiration == "2026-05-14T12:00:00Z"
        assert new_client.refresh_token == "REF"
        assert new_client.refresh_token_expiration == "2026-08-11T12:00:00Z"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__error_response_raises(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"error": "Invalid credentials"})

        with pytest.raises(AuthenticationError):
            await new_client.login()

        assert new_client.token is None


class TestClubLogin:
    """The club API has its own login, separate from the core API's."""

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__happy_path(
        self, mock_post: MagicMock, new_club_client: SpondClub
    ) -> None:
        mock_post.return_value = fake_response({"loginToken": "CLUB"})

        await new_club_client.login()

        mock_post.assert_called_once_with(
            "https://api.spond.com/club/v1/login",
            json={"email": MOCK_USERNAME, "password": MOCK_PASSWORD},
            allow_redirects=False,
        )
        assert new_club_client.token == "CLUB"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__sms_challenge_is_not_supported(
        self, mock_post: MagicMock, new_club_client: SpondClub
    ) -> None:
        mock_post.side_effect = [fake_response(SMS_CHALLENGE)]

        with pytest.raises(AuthenticationError, match="not supported by SpondClub"):
            await new_club_client.login()

    @pytest.mark.asyncio
    async def test_sms_and_refresh_methods_are_not_supported(
        self, new_club_client: SpondClub
    ) -> None:

        with pytest.raises(NotImplementedError):
            await new_club_client.login_2fa("123456")
        with pytest.raises(NotImplementedError):
            await new_club_client.resend_2fa()
        with pytest.raises(NotImplementedError):
            new_club_client.resume_challenge("TOKEN", "****00")
        with pytest.raises(NotImplementedError):
            await new_club_client.refresh_access_token()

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
        assert params == [
            "self",
            "group_id",
            "max_posts",
            "include_comments",
            "max_timestamp",
            "prev_id",
        ]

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


API = "https://api.spond.com/core/v1/"
CHALLENGE_TOKEN = "CHALLENGE_TOKEN"
CHALLENGE_PHONE = "****00"
SMS_CHALLENGE = {
    "token": CHALLENGE_TOKEN,
    "phoneNumber": CHALLENGE_PHONE,
    "channel": "sms",
}
ACCESS_TOKEN = "ACCESS_TOKEN"
REFRESH_TOKEN = "REFRESH_TOKEN"
LOGIN_SUCCESS = {
    "accessToken": {"token": ACCESS_TOKEN, "expiration": "2026-05-14T12:00:00Z"},
    "refreshToken": {"token": REFRESH_TOKEN, "expiration": "2026-08-11T12:00:00Z"},
}


class TestSmsTwoFactor:
    """SMS 2FA: one password POST, then verify. Never a second login."""

    def test_exceptions_are_authentication_errors(self) -> None:
        assert issubclass(TwoFactorRequired, AuthenticationError)
        assert issubclass(LoginAttemptsExceeded, AuthenticationError)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__sms_challenge_raises_and_is_not_retried(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(SMS_CHALLENGE)

        with pytest.raises(TwoFactorRequired) as first:
            await new_client.login()
        with pytest.raises(TwoFactorRequired) as second:
            await new_client.login()

        mock_post.assert_called_once_with(
            f"{API}auth2/login",
            json={"email": MOCK_USERNAME, "password": MOCK_PASSWORD},
            allow_redirects=False,
        )
        for raised in (first.value, second.value):
            assert raised.token == CHALLENGE_TOKEN
            assert raised.phone_number == CHALLENGE_PHONE
            assert raised.channel == "sms"
            message = str(raised)
            assert CHALLENGE_TOKEN not in message
            assert CHALLENGE_PHONE not in message
            assert "phoneNumber" not in message
        assert new_client.token is None

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__challenge_without_sms_channel_stays_generic(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """A body with `token` but no SMS channel is not a 2FA challenge.

        The token must still be dropped from the error message.
        """
        mock_post.return_value = fake_response(
            {
                "token": "LEAKED_CHALLENGE",
                "phoneNumber": CHALLENGE_PHONE,
                "errorKey": "twoFactorRequired",
            }
        )

        with pytest.raises(AuthenticationError) as exc_info:
            await new_client.login()

        assert not isinstance(exc_info.value, TwoFactorRequired)
        message = str(exc_info.value)
        assert "LEAKED_CHALLENGE" not in message
        assert CHALLENGE_PHONE not in message
        assert "twoFactorRequired" in message

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login_2fa__submits_code_and_stores_tokens(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(LOGIN_SUCCESS),
        ]

        with pytest.raises(TwoFactorRequired):
            await new_client.login()
        await new_client.login_2fa(" 123456 ")

        assert new_client.token == ACCESS_TOKEN
        assert new_client.refresh_token == REFRESH_TOKEN
        assert new_client._challenge is None
        verify = mock_post.call_args_list[1]
        assert verify.args[0] == f"{API}auth2/2fa/verify"
        assert verify.kwargs["json"] == {
            "token": CHALLENGE_TOKEN,
            "code": "123456",
            "phoneNumber": CHALLENGE_PHONE,
        }

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login_2fa__rejected_code_keeps_challenge_for_retry(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response({"error": "Invalid code", "token": CHALLENGE_TOKEN}),
            fake_response(LOGIN_SUCCESS),
        ]

        with pytest.raises(TwoFactorRequired):
            await new_client.login()
        with pytest.raises(AuthenticationError) as exc_info:
            await new_client.login_2fa("000000")
        assert not isinstance(exc_info.value, TwoFactorRequired)
        assert CHALLENGE_TOKEN not in str(exc_info.value)
        assert "Invalid code" in str(exc_info.value)

        await new_client.login_2fa("123456")

        assert new_client.token == ACCESS_TOKEN
        assert [call.args[0] for call in mock_post.call_args_list] == [
            f"{API}auth2/login",
            f"{API}auth2/2fa/verify",
            f"{API}auth2/2fa/verify",
        ]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", ["", "   ", None, 123456])
    @patch("aiohttp.ClientSession.post")
    async def test_login_2fa__blank_code_does_not_post(
        self, mock_post: MagicMock, code: str, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(SMS_CHALLENGE)
        with pytest.raises(TwoFactorRequired):
            await new_client.login()

        with pytest.raises(AuthenticationError, match="kept"):
            await new_client.login_2fa(code)

        mock_post.assert_called_once()
        assert new_client._challenge == (CHALLENGE_TOKEN, CHALLENGE_PHONE, "sms", None)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login_2fa__without_challenge_does_not_post(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        with pytest.raises(AuthenticationError, match="login\\(\\)"):
            await new_client.login_2fa("123456")
        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__posts_challenge_token_and_updates_it(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        renewed = {
            "token": "CHALLENGE_TOKEN_2",
            "phoneNumber": CHALLENGE_PHONE,
            "channel": "sms",
        }
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(renewed),
            fake_response(LOGIN_SUCCESS),
        ]
        with pytest.raises(TwoFactorRequired):
            await new_client.login()

        await new_client.resend_2fa()
        await new_client.login_2fa("123456")

        resend = mock_post.call_args_list[1]
        assert resend.args[0] == f"{API}auth2/2fa/resend"
        assert resend.kwargs["json"] == {"token": CHALLENGE_TOKEN}
        verify = mock_post.call_args_list[2]
        assert verify.kwargs["json"]["token"] == "CHALLENGE_TOKEN_2"
        assert [call.args[0] for call in mock_post.call_args_list].count(
            f"{API}auth2/login"
        ) == 1

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__error_keeps_the_original_challenge(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response({"errorKey": "expired", "message": "challenge ended"}),
        ]
        with pytest.raises(TwoFactorRequired):
            await new_client.login()

        with pytest.raises(AuthenticationError, match="expired") as exc_info:
            await new_client.resend_2fa()

        assert new_client._challenge == (CHALLENGE_TOKEN, CHALLENGE_PHONE, "sms", None)
        assert CHALLENGE_TOKEN not in str(exc_info.value)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__http_failure_raises(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """An error page without a JSON body is not a successful resend."""
        failure = fake_response(status=503)
        mock_post.side_effect = [failure]
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        with pytest.raises(SpondAPIError, match="503"):
            await new_client.resend_2fa()

        assert new_client._challenge == (CHALLENGE_TOKEN, CHALLENGE_PHONE, "sms", None)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__empty_body_is_accepted(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [fake_response(None)]
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        await new_client.resend_2fa()

        assert new_client._challenge == (CHALLENGE_TOKEN, CHALLENGE_PHONE, "sms", None)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__token_only_reply_keeps_the_phone_number(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [
            fake_response({"token": "CHALLENGE_TOKEN_2"}),
            fake_response(LOGIN_SUCCESS),
        ]
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        await new_client.resend_2fa()
        await new_client.login_2fa("123456")

        assert mock_post.call_args.kwargs["json"] == {
            "token": "CHALLENGE_TOKEN_2",
            "code": "123456",
            "phoneNumber": CHALLENGE_PHONE,
        }

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__late_reply_does_not_restore_challenge(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """The code may be verified before the reply to a resend arrives."""
        verified = asyncio.Event()
        resend = fake_response({**SMS_CHALLENGE, "token": "CHALLENGE_TOKEN_2"})

        async def late_response() -> MagicMock:
            await verified.wait()
            return resend.response

        resend.__aenter__ = AsyncMock(side_effect=late_response)
        mock_post.side_effect = [resend, fake_response(LOGIN_SUCCESS)]
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        resending = asyncio.create_task(new_client.resend_2fa())
        await asyncio.sleep(0)
        await new_client.login_2fa("123456")
        verified.set()
        await resending

        assert new_client.token == ACCESS_TOKEN
        assert new_client._challenge is None

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resend_2fa__without_challenge_does_not_post(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        with pytest.raises(AuthenticationError, match="resend_2fa"):
            await new_client.resend_2fa()
        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__code_provider_verifies_without_a_second_login(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(LOGIN_SUCCESS),
        ]
        seen = {}

        async def provide(challenge: TwoFactorRequired) -> str:
            seen["token"] = challenge.token
            seen["phone"] = challenge.phone_number
            seen["channel"] = challenge.channel
            return "123456"

        client = make_client(two_factor_code=provide)
        await client.login()

        assert seen == {
            "token": CHALLENGE_TOKEN,
            "phone": CHALLENGE_PHONE,
            "channel": "sms",
        }
        assert client.token == ACCESS_TOKEN
        assert [call.args[0] for call in mock_post.call_args_list] == [
            f"{API}auth2/login",
            f"{API}auth2/2fa/verify",
        ]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__sync_provider_can_be_attached_after_the_challenge(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """Setting `two_factor_code` later must not repeat the password POST."""
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(LOGIN_SUCCESS),
        ]
        with pytest.raises(TwoFactorRequired):
            await new_client.login()

        new_client.two_factor_code = lambda challenge: "654321"
        await new_client.login()

        assert new_client.token == ACCESS_TOKEN
        assert mock_post.call_args_list[1].kwargs["json"]["code"] == "654321"
        assert [call.args[0] for call in mock_post.call_args_list].count(
            f"{API}auth2/login"
        ) == 1

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login__access_token_wins_over_a_challenge_body(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """A body that already carries an access token is a finished login."""
        mock_post.return_value = fake_response({**SMS_CHALLENGE, **LOGIN_SUCCESS})

        await new_client.login()

        assert new_client.token == ACCESS_TOKEN
        assert new_client._challenge is None
        mock_post.assert_called_once()


class TestResumeChallenge:
    """A challenge captured in one process can be verified in another."""

    def test_as_dict_is_json_and_stays_out_of_the_message(self) -> None:
        challenge = TwoFactorRequired(CHALLENGE_TOKEN, CHALLENGE_PHONE, "sms")
        saved = json.loads(json.dumps(challenge.as_dict()))

        assert saved == {
            "token": CHALLENGE_TOKEN,
            "phone_number": CHALLENGE_PHONE,
            "channel": "sms",
            "email": None,
        }
        assert CHALLENGE_TOKEN not in str(challenge)
        assert CHALLENGE_PHONE not in str(challenge)

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resumed_challenge_verifies_without_posting_the_password(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(LOGIN_SUCCESS)
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        with pytest.raises(TwoFactorRequired) as exc_info:
            await new_client.login()
        assert exc_info.value.channel == "sms"
        assert exc_info.value.as_dict()["token"] == CHALLENGE_TOKEN
        mock_post.assert_not_called()

        await new_client.login_2fa("123456")

        mock_post.assert_called_once_with(
            f"{API}auth2/2fa/verify",
            json={
                "token": CHALLENGE_TOKEN,
                "code": "123456",
                "phoneNumber": CHALLENGE_PHONE,
            },
            allow_redirects=False,
        )
        assert new_client.token == ACCESS_TOKEN

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resume_challenge_round_trip_skips_the_password_post(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(LOGIN_SUCCESS),
        ]
        first = make_client()
        with pytest.raises(TwoFactorRequired) as started:
            await first.login()
        saved = json.loads(json.dumps(started.value.as_dict()))

        second = make_client()
        second.resume_challenge(**saved)
        with pytest.raises(TwoFactorRequired) as resumed:
            await second.login()
        assert resumed.value.as_dict() == saved

        await second.login_2fa("123456")

        assert second.token == ACCESS_TOKEN
        assert [call.args[0] for call in mock_post.call_args_list] == [
            f"{API}auth2/login",
            f"{API}auth2/2fa/verify",
        ]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_resume_challenge_replaces_a_previous_challenge(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(LOGIN_SUCCESS)
        new_client.resume_challenge("OLD_CHALLENGE", "****11")
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        await new_client.login_2fa("123456")

        mock_post.assert_called_once_with(
            f"{API}auth2/2fa/verify",
            json={
                "token": CHALLENGE_TOKEN,
                "code": "123456",
                "phoneNumber": CHALLENGE_PHONE,
            },
            allow_redirects=False,
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_resumed_challenge_does_not_log_in_on_api_call(
        self, mock_post: MagicMock, mock_get: MagicMock, new_client: Spond
    ) -> None:
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        with pytest.raises(TwoFactorRequired):
            await new_client.get_event("ID1")

        mock_post.assert_not_called()
        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_incomplete_challenge_is_rejected(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        with pytest.raises(ValueError):
            new_client.resume_challenge("", CHALLENGE_PHONE)
        with pytest.raises(ValueError):
            new_client.resume_challenge(CHALLENGE_TOKEN, "   ")
        with pytest.raises(ValueError):
            new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE, channel="")
        with pytest.raises(ValueError):
            new_client.resume_challenge(None, CHALLENGE_PHONE)  # type: ignore[arg-type]

        mock_post.assert_not_called()
        assert new_client._challenge is None


class TestLoginLockout:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body",
        [
            {
                "errorKey": "outOfLoginAttempts",
                "errorCode": 1002,
                "token": "LOCKOUT_SECRET",
                "phoneNumber": CHALLENGE_PHONE,
            },
            {"code": 1002, "token": "LOCKOUT_SECRET"},
            {"errorCode": "1002"},
        ],
    )
    @patch("aiohttp.ClientSession.post")
    async def test_login__lockout_is_explicit_and_not_retried(
        self, mock_post: MagicMock, body: JSONDict, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(body)

        with pytest.raises(LoginAttemptsExceeded) as first:
            await new_client.login()
        with pytest.raises(LoginAttemptsExceeded) as second:
            await new_client.login()

        mock_post.assert_called_once()
        for raised in (first.value, second.value):
            message = str(raised)
            assert "outOfLoginAttempts" in message
            assert "1002" in message
            assert "LOCKOUT_SECRET" not in message
            assert CHALLENGE_PHONE not in message
        assert new_client.token is None
        assert new_client._challenge is None

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_login_2fa__after_lockout_does_not_post(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [fake_response({"errorKey": "outOfLoginAttempts"})]
        with pytest.raises(LoginAttemptsExceeded):
            await new_client.login()
        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        with pytest.raises(LoginAttemptsExceeded):
            await new_client.login_2fa("123456")

        mock_post.assert_called_once()


class TestLoginOutage:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("body", [None, [], {"token": "SECRET"}])
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_client_can_be_used_after_an_outage(
        self,
        mock_post: MagicMock,
        mock_get: MagicMock,
        body: JSONDict | list[JSONDict] | None,
        new_client: Spond,
    ) -> None:
        outage = fake_response(body, status=502)
        mock_post.side_effect = [outage, fake_response(LOGIN_SUCCESS)]
        mock_get.return_value = fake_response([])

        with pytest.raises(SpondAPIError, match="502") as exc_info:
            await new_client.get_groups()
        assert "SECRET" not in str(exc_info.value)
        assert await new_client.get_groups() == []

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_error_page_is_not_a_refused_login(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        error_page = fake_response(None, status=403)
        mock_post.return_value = error_page

        with pytest.raises(SpondAPIError, match="403"):
            await new_client.login()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refused_login_is_an_authentication_error(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        refused = fake_response({"message": "Wrong password"}, status=401)
        mock_post.return_value = refused

        with pytest.raises(AuthenticationError, match="Wrong password"):
            await new_client.login()


class TestConcurrentLogin:
    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_concurrent_logins_share_one_challenge(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        """Each password login sends an SMS, so only one may be posted."""
        challenge = fake_response(SMS_CHALLENGE)

        async def slow_response() -> MagicMock:
            await asyncio.sleep(0)  # Lets the other login start.
            return challenge.response

        challenge.__aenter__ = AsyncMock(side_effect=slow_response)
        mock_post.return_value = challenge

        results = await asyncio.gather(
            new_client.login(), new_client.login(), return_exceptions=True
        )

        assert [type(result) for result in results] == [TwoFactorRequired] * 2
        mock_post.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_cancelled_caller_does_not_cancel_login_for_others(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [fake_response(LOGIN_SUCCESS)]

        cancelled = asyncio.create_task(new_client.login())
        waiting = asyncio.create_task(new_client.login())
        await asyncio.sleep(0)
        cancelled.cancel()
        await waiting

        assert new_client.token == ACCESS_TOKEN
        mock_post.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_failed_login_can_be_tried_again(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.side_effect = [
            fake_response({"error": "down"}),
            fake_response(LOGIN_SUCCESS),
        ]

        with pytest.raises(AuthenticationError):
            await new_client.login()
        await new_client.login()

        assert new_client.token == ACCESS_TOKEN


class TestTokenReuse:
    @pytest.mark.asyncio
    async def test_constructor_stores_saved_tokens(
        self, make_client: Callable[..., Spond]
    ) -> None:
        client = make_client(
            access_token=ACCESS_TOKEN,
            refresh_token=REFRESH_TOKEN,
        )
        assert client.token == ACCESS_TOKEN
        assert client.refresh_token == REFRESH_TOKEN

        club = SpondClub(MOCK_USERNAME, MOCK_PASSWORD, access_token="CLUB_ACCESS")
        await club.clientsession.close()
        assert club.token == "CLUB_ACCESS"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    @patch("aiohttp.ClientSession.get")
    async def test_saved_access_token_skips_login(
        self,
        mock_get: MagicMock,
        mock_post: MagicMock,
        make_client: Callable[..., Spond],
    ) -> None:
        client = make_client(access_token=ACCESS_TOKEN)
        mock_get.return_value = fake_response({"id": "ID1", "heading": "Event One"})

        event = await client.get_event("ID1")

        assert event["id"] == "ID1"
        mock_post.assert_not_called()
        assert (
            mock_get.call_args.kwargs["headers"]["Authorization"]
            == f"Bearer {ACCESS_TOKEN}"
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refresh_access_token__posts_value_and_rotates(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.return_value = fake_response(
            {
                "accessToken": {
                    "token": "ACCESS_TOKEN_2",
                    "expiration": "2026-06-01T00:00:00Z",
                },
                "refreshToken": {
                    "token": "REFRESH_TOKEN_2",
                    "expiration": "2026-09-01T00:00:00Z",
                },
            }
        )
        client = make_client(refresh_token="REFRESH_OLD")

        await client.refresh_access_token()

        mock_post.assert_called_once_with(
            f"{API}auth2/login/refresh",
            json={"value": "REFRESH_OLD"},
            allow_redirects=False,
        )
        assert client.token == "ACCESS_TOKEN_2"
        assert client.token_expiration == "2026-06-01T00:00:00Z"
        assert client.refresh_token == "REFRESH_TOKEN_2"
        assert client.refresh_token_expiration == "2026-09-01T00:00:00Z"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refresh_access_token__keeps_refresh_token_when_omitted(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.return_value = fake_response(
            {
                "accessToken": {
                    "token": "ACCESS_TOKEN_2",
                    "expiration": "2026-06-01T00:00:00Z",
                }
            }
        )
        client = make_client(
            access_token="ACCESS_OLD",
            refresh_token="REFRESH_OLD",
        )

        await client.refresh_access_token()

        assert client.token == "ACCESS_TOKEN_2"
        assert client.refresh_token == "REFRESH_OLD"

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refresh_access_token__failure_keeps_previous_tokens(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.return_value = fake_response({"error": "invalid refresh token"})
        client = make_client(
            access_token="ACCESS_OLD",
            refresh_token="REFRESH_OLD",
        )

        with pytest.raises(
            AuthenticationError, match="invalid refresh token"
        ) as exc_info:
            await client.refresh_access_token()

        assert not isinstance(exc_info.value, LoginAttemptsExceeded)
        assert client.token == "ACCESS_OLD"
        assert client.refresh_token == "REFRESH_OLD"
        mock_post.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refresh_access_token__missing_token_does_not_post(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        with pytest.raises(AuthenticationError, match="refresh token"):
            await new_client.refresh_access_token()
        mock_post.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_refresh_access_token__lockout_is_not_retried(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.return_value = fake_response(
            {"errorKey": "outOfLoginAttempts", "errorCode": 1002}
        )
        client = make_client(refresh_token="REFRESH_OLD")

        with pytest.raises(LoginAttemptsExceeded):
            await client.refresh_access_token()
        with pytest.raises(LoginAttemptsExceeded):
            await client.refresh_access_token()

        mock_post.assert_called_once()


class TestAuthenticationDecoratorSession:
    """The client can be used again after a failed login, but not in a lockout."""

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__two_factor_does_not_log_in_again(
        self, mock_post: MagicMock, mock_get: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(SMS_CHALLENGE)

        with pytest.raises(TwoFactorRequired):
            await new_client.get_event("ID1")
        with pytest.raises(TwoFactorRequired):
            await new_client.get_event("ID1")

        mock_post.assert_called_once()
        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__code_provider_then_fetches(
        self,
        mock_post: MagicMock,
        mock_get: MagicMock,
        make_client: Callable[..., Spond],
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response(LOGIN_SUCCESS),
        ]
        mock_get.return_value = fake_response({"id": "ID1", "heading": "Event One"})

        async def provide(_challenge: TwoFactorRequired) -> str:
            return "123456"

        client = make_client(two_factor_code=provide)
        event = await client.get_event("ID1")

        assert event["id"] == "ID1"
        assert [call.args[0] for call in mock_post.call_args_list] == [
            f"{API}auth2/login",
            f"{API}auth2/2fa/verify",
        ]
        assert (
            mock_get.call_args.kwargs["headers"]["Authorization"]
            == f"Bearer {ACCESS_TOKEN}"
        )

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__rejected_code_can_be_retried(
        self,
        mock_post: MagicMock,
        mock_get: MagicMock,
        make_client: Callable[..., Spond],
    ) -> None:
        mock_post.side_effect = [
            fake_response(SMS_CHALLENGE),
            fake_response({"error": "Invalid code"}),
            fake_response(LOGIN_SUCCESS),
        ]
        mock_get.return_value = fake_response({"id": "ID1", "heading": "Event One"})

        async def provide(_challenge: TwoFactorRequired) -> str:
            return "000000"

        client = make_client(two_factor_code=provide)

        with pytest.raises(AuthenticationError, match="Invalid code"):
            await client.get_event("ID1")

        mock_get.assert_not_called()

        await client.login_2fa("123456")
        event = await client.get_event("ID1")

        assert event["id"] == "ID1"
        assert [call.args[0] for call in mock_post.call_args_list] == [
            f"{API}auth2/login",
            f"{API}auth2/2fa/verify",
            f"{API}auth2/2fa/verify",
        ]

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__lockout_does_not_log_in_again(
        self, mock_post: MagicMock, mock_get: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response(
            {"errorKey": "outOfLoginAttempts", "errorCode": 1002}
        )

        with pytest.raises(LoginAttemptsExceeded):
            await new_client.get_event("ID1")
        with pytest.raises(LoginAttemptsExceeded):
            await new_client.get_event("ID1")

        mock_post.assert_called_once()
        mock_get.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("status", "body"),
        [
            (307, None),
            (403, []),
            (429, {"message": "Too many requests"}),
            (429, []),
            (502, {"message": "Bad gateway"}),
        ],
    )
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__works_after_a_failed_login(
        self,
        mock_post: MagicMock,
        mock_get: MagicMock,
        status: int,
        body: JSONDict | list[JSONDict],
        new_client: Spond,
    ) -> None:
        failed = fake_response(body, status=status)
        mock_post.side_effect = [failed, fake_response(LOGIN_SUCCESS)]
        mock_get.return_value = fake_response([])

        with pytest.raises(SpondAPIError, match=str(status)):
            await new_client.get_groups()
        assert not new_client.clientsession.closed
        assert await new_client.get_groups() == []

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.get")
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__refused_login_is_only_tried_again_by_login(
        self, mock_post: MagicMock, mock_get: MagicMock, new_client: Spond
    ) -> None:
        refused = fake_response({"message": "Wrong password"}, status=401)
        mock_post.side_effect = [refused, fake_response(LOGIN_SUCCESS)]
        mock_get.return_value = fake_response([])

        for _ in range(3):
            with pytest.raises(AuthenticationError, match="Wrong password"):
                await new_client.get_groups()
        mock_post.assert_called_once()

        await new_client.login()
        assert await new_client.get_groups() == []

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__restored_challenge_replaces_a_refused_login(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        mock_post.return_value = fake_response({"message": "Wrong password"})
        with pytest.raises(AuthenticationError, match="Wrong password"):
            await new_client.get_groups()

        new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)

        with pytest.raises(TwoFactorRequired):
            await new_client.get_groups()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_lockout_with_status_429_is_still_a_lockout(
        self, mock_post: MagicMock, new_client: Spond
    ) -> None:
        locked = fake_response({"errorKey": "outOfLoginAttempts"}, status=429)
        mock_post.return_value = locked

        for _ in range(2):
            with pytest.raises(LoginAttemptsExceeded):
                await new_client.get_groups()
        mock_post.assert_called_once()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__lockout_replaces_a_refused_login(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.side_effect = [
            fake_response({"message": "Wrong password"}),
            fake_response({"errorKey": "outOfLoginAttempts"}),
        ]
        client = make_client(refresh_token=REFRESH_TOKEN)

        with pytest.raises(AuthenticationError, match="Wrong password"):
            await client.get_groups()
        with pytest.raises(LoginAttemptsExceeded):
            await client.refresh_access_token()
        with pytest.raises(LoginAttemptsExceeded):
            await client.get_groups()

    @pytest.mark.asyncio
    @patch("aiohttp.ClientSession.post")
    async def test_api_call__new_challenge_replaces_a_refused_login(
        self, mock_post: MagicMock, make_client: Callable[..., Spond]
    ) -> None:
        mock_post.side_effect = [
            fake_response({"message": "Wrong password"}),
            fake_response(SMS_CHALLENGE),
        ]
        client = make_client(refresh_token=REFRESH_TOKEN)

        with pytest.raises(AuthenticationError, match="Wrong password"):
            await client.get_groups()
        with pytest.raises(TwoFactorRequired):
            await client.refresh_access_token()
        with pytest.raises(TwoFactorRequired):
            await client.get_groups()

    @pytest.mark.asyncio
    async def test_login_requests_do_not_follow_redirects(
        self, new_client: Spond
    ) -> None:
        with patch("aiohttp.ClientSession.post") as mock_post:
            mock_post.side_effect = lambda *_args, **_kwargs: fake_response(
                LOGIN_SUCCESS
            )
            await new_client.login()
            await new_client.refresh_access_token()
            new_client.resume_challenge(CHALLENGE_TOKEN, CHALLENGE_PHONE)
            await new_client.resend_2fa()
            await new_client.login_2fa("123456")

        assert mock_post.call_count == 4
        for call in mock_post.call_args_list:
            assert call.kwargs["allow_redirects"] is False
