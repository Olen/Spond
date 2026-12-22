#!/usr/bin/env python3
"""Core Spond API client.

This module contains the `Spond` class, the main entrypoint to the
[Spond](https://spond.com/) consumer API: account profile, groups, members,
events, posts, and chats. For the separate Spond Club finance API, see
`spond.club`.
"""

from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, ClassVar

from . import JSONDict
from ._event_template import _EVENT_TEMPLATE
from .base import _SpondBase

if TYPE_CHECKING:
    from datetime import datetime

    from spond import TwoFactorCodeProvider


class Spond(_SpondBase):
    """Async client for the Spond consumer API.

    Authentication happens lazily on the first API call (via the
    `require_authentication` decorator inherited from `spond.base._SpondBase`);
    you do not need to call `login()` explicitly.

    Accounts with SMS two-factor authentication do not receive an access
    token from the password step. That call raises `TwoFactorRequired`
    (or, if `two_factor_code` was passed, submits the code it returns).
    Finish the login with `await login_2fa(code)`. Do not call `login()`
    again to obtain a new SMS — use `resend_2fa()`. Too many password
    logins lock the account (`LoginAttemptsExceeded`). A challenge can be
    continued in another process with `resume_challenge()` or the
    `challenge_token` and `challenge_phone` constructor arguments, then
    `login_2fa()`, without posting the password again. Accounts without
    SMS two-factor authentication are unchanged.

    Several `get_*` methods cache their last response on the instance
    (`self.groups`, `self.events`, `self.posts`, `self.messages`,
    `self.profile`). This lets lookup helpers like `get_group(uid)` and
    `get_person(user)` avoid re-fetching when called repeatedly. To force a
    refresh, set the relevant attribute to `None` and call the `get_*` method
    again, or call the underlying `get_*s()` method directly.

    Remember to close the underlying aiohttp session when finished:

    ```python
    s = Spond(username="...", password="...")
    try:
        groups = await s.get_groups()
        ...
    finally:
        await s.clientsession.close()
    ```

    Example
    -------
    ```python
    import asyncio
    from spond import spond

    async def main() -> None:
        s = spond.Spond(username="me@example.invalid", password="secret")
        groups = await s.get_groups()
        for g in groups:
            print(g["name"])
        await s.clientsession.close()

    asyncio.run(main())
    ```
    """

    _API_BASE_URL: ClassVar = "https://api.spond.com/core/v1/"
    _DT_FORMAT: ClassVar = "%Y-%m-%dT00:00:00.000Z"
    _EVENT_TEMPLATE: ClassVar = _EVENT_TEMPLATE
    _EVENT: ClassVar = "event"
    _GROUP: ClassVar = "group"

    def __init__(
        self,
        username: str,
        password: str,
        *,
        access_token: str | None = None,
        refresh_token: str | None = None,
        two_factor_code: TwoFactorCodeProvider | None = None,
        challenge_token: str | None = None,
        challenge_phone: str | None = None,
        challenge_channel: str = "sms",
    ) -> None:
        """Construct a Spond client.

        The credentials are stored on the instance and used to obtain an access
        token on the first authenticated call. An aiohttp `ClientSession` is
        opened immediately; close it via `await s.clientsession.close()`
        (where `s` is the constructed instance) when finished, to avoid
        `Unclosed client session` warnings.

        Parameters
        ----------
        username : str
            Spond account email address.
        password : str
            Spond account password. Accounts with SMS two-factor
            authentication also need `login_2fa()` (or `two_factor_code`).
        access_token : str, optional
            Bearer token saved from an earlier login. Authenticated calls
            then skip `login()` until `self.token` is cleared.
        refresh_token : str, optional
            Refresh token for `refresh_access_token()`. Also set from a
            successful login when Spond returns one.
        two_factor_code : callable, optional
            Receives the `TwoFactorRequired` challenge and returns the SMS
            code (sync or async). When omitted, `login()` raises
            `TwoFactorRequired`.
        challenge_token : str, optional
            Saved SMS challenge token (`TwoFactorRequired.as_dict()`).
            Pass `challenge_phone` as well. Does not log in by itself.
        challenge_phone : str, optional
            Saved `phoneNumber` for that challenge.
        challenge_channel : str, optional
            Saved delivery channel. Defaults to ``"sms"``.
        """
        super().__init__(
            username,
            password,
            self._API_BASE_URL,
            access_token=access_token,
            refresh_token=refresh_token,
            two_factor_code=two_factor_code,
            challenge_token=challenge_token,
            challenge_phone=challenge_phone,
            challenge_channel=challenge_channel,
        )
        self._chat_url: str | None = None
        self._auth: str | None = None
        self.groups: list[JSONDict] | None = None
        self.events: list[JSONDict] | None = None
        self.posts: list[JSONDict] | None = None
        self.messages: list[JSONDict] | None = None
        self.profile: JSONDict | None = None
        self.formations: list[JSONDict] | None = None

    async def _login_chat(self) -> None:
        """Perform the secondary handshake with Spond's chat server.

        The chat API lives on a separate host and uses its own short-lived
        token (`self._auth`) rather than the regular Bearer token used by the
        core API. This method is called lazily by `get_messages`,
        `send_message`, and `_continue_chat` on their first use; the resulting
        `self._chat_url` and `self._auth` are cached for the lifetime of the
        client.
        """
        api_chat_url = f"{self.api_url}chat"
        async with self._request("post", api_chat_url) as r:
            result = await r.json()
        self._chat_url = result["url"]
        self._auth = result["auth"]

    @_SpondBase.require_authentication
    async def get_profile(self) -> JSONDict:
        """Retrieve the authenticated user's profile.

        The profile dict includes at least the user's `id`, `firstName`, and
        `lastName`, plus contact details and account preferences. The full
        response is cached on `self.profile`.

        Returns
        -------
        JSONDict
            The profile object as returned by the Spond API.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self._API_BASE_URL}profile"
        async with self._request("get", url) as r:
            self.profile = await r.json()
            return self.profile

    @_SpondBase.require_authentication
    async def get_groups(self) -> list[JSONDict]:
        """Retrieve every group the authenticated user is a member of.

        Each group dict includes a `members` list, with each member dict
        containing `id`, `firstName`, `lastName`, and (for child profiles
        managed by another account) a nested `guardians` list of the same
        shape. The full response is cached on `self.groups` and reused by
        `get_group(uid)` and `get_person(user)`.

        Returns
        -------
        list[JSONDict]
            A list of groups, each represented as a dictionary. Empty if the
            account has no groups.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}groups/"
        async with self._request("get", url) as r:
            self.groups = await r.json()
            return self.groups

    async def get_group(self, uid: str) -> JSONDict:
        """Look up a single group by its unique id.

        Searches the cached `self.groups` (populated by `get_groups()` on
        first call). To force a refresh, set `self.groups = None` first.

        Parameters
        ----------
        uid : str
            UID of the group.

        Returns
        -------
        JSONDict
            The group's details, with the same shape as elements returned by
            `get_groups()`.

        Raises
        ------
        KeyError
            If no group with the given id is found (or the user has no groups).
        """
        return await self._get_entity(self._GROUP, uid)

    @_SpondBase.require_authentication
    async def get_person(self, user: str) -> JSONDict:
        """Look up a member or guardian by any of several identifiers.

        Searches every member of every cached group (and each member's
        `guardians` list). The first match wins. The cache `self.groups` is
        populated by `get_groups()` if empty.

        Parameters
        ----------
        user : str
            Identifier to match against. Accepted forms:

            - the member's `id`
            - the member's email (exact match)
            - first and last name joined by a single space
              (e.g. `"Ola Thoresen"`)
            - the member's `profile.id` (different from `id` for child profiles)

        Returns
        -------
        JSONDict
            The first matching member or guardian dict. Shape matches the
            entries in a group's `members` list from `get_groups()`.

        Raises
        ------
        KeyError
            If no match is found across any group or guardian.
        """
        groups = self.groups or await self.get_groups()
        for group in groups:
            for member in group["members"]:
                if self._match_person(member, user):
                    return member
                if "guardians" in member:
                    for guardian in member["guardians"]:
                        if self._match_person(guardian, user):
                            return guardian
        errmsg = f"No person matched with identifier '{user}'."
        raise KeyError(errmsg)

    @staticmethod
    def _match_person(person: JSONDict, match_str: str) -> bool:
        """Return True if `match_str` matches any of the person's identifiers.

        Used internally by `get_person` to scan group members and guardians.
        See `get_person` for the list of accepted identifier forms.

        Parameters
        ----------
        person : JSONDict
            A member or guardian dict from a group's `members` list.
        match_str : str
            The identifier to test against.

        Returns
        -------
        bool
            True on first matching identifier; False otherwise.
        """
        return (
            person["id"] == match_str
            or ("email" in person and person["email"]) == match_str
            or person["firstName"] + " " + person["lastName"] == match_str
            or ("profile" in person and person["profile"]["id"] == match_str)
        )

    @_SpondBase.require_authentication
    async def get_posts(
        self,
        group_id: str | None = None,
        max_posts: int = 20,
        include_comments: bool = True,
        max_timestamp: datetime | None = None,
        prev_id: str | None = None,
    ) -> list[JSONDict]:
        """
        Retrieve posts from group walls.

        Posts are announcements/messages posted to group walls, as opposed to
        chat messages or events.

        Parameters
        ----------
        group_id : str, optional
            Filter by group. Uses `groupId` API parameter.
        max_posts : int, optional
            Set a limit on the number of posts returned.
            For performance reasons, defaults to 20.
            Uses `max` API parameter.
        include_comments : bool, optional
            Include comments on posts.
            Defaults to True.
            Uses `includeComments` API parameter.
        max_timestamp : datetime, optional
            Only include posts published at or before this time. Must be
            timezone-aware.
            Uses `maxTimestamp` API parameter.
        prev_id : str, optional
            UID of the last post you already have, to leave it out of the
            result. Needs `max_timestamp`.
            Uses `prevId` API parameter.

        Returns
        -------
        list[JSONDict]
            A list of posts, each represented as a dictionary. Empty if no
            posts are available.

        Raises
        ------
        ValueError
            Raised when `max_timestamp` is timezone-naive, when `prev_id` is
            given without `max_timestamp`, or when the request to the API
            fails.

        Example
        -------
        Get the next page of older posts:

        ```python
        last = posts[-1]
        older = await s.get_posts(
            max_timestamp=datetime.fromisoformat(last["timestamp"]),
            prev_id=last["id"],
        )
        ```
        """
        if max_timestamp is not None and max_timestamp.utcoffset() is None:
            raise ValueError("`max_timestamp` must be a timezone-aware datetime.")
        if prev_id is not None and max_timestamp is None:
            raise ValueError("`prev_id` needs `max_timestamp`.")

        url = f"{self.api_url}posts/"
        params: dict[str, str] = {
            "type": "PLAIN",
            "max": str(max_posts),
            "includeComments": str(include_comments).lower(),
        }
        if group_id:
            params["groupId"] = group_id
        if max_timestamp is not None:
            params["maxTimestamp"] = self._to_api_timestamp(max_timestamp)
        if prev_id is not None:
            params["prevId"] = prev_id

        async with self._request("get", url, params=params) as r:
            self.posts = await r.json()
            return self.posts

    @_SpondBase.require_authentication
    async def create_post(
        self,
        group_id: str,
        title: str,
        body: str,
        comments_disabled: bool = False,
    ) -> JSONDict:
        """Publish a new post on a group wall.

        The post is visible to all members of the group, and members are
        notified as they would be for a post created in the Spond app.

        Parameters
        ----------
        group_id : str
            UID of the group whose wall to post on.
        title : str
            Post title.
        body : str
            Post text.
        comments_disabled : bool, optional
            Prevent members from commenting on the post. Defaults to False.

        Returns
        -------
        JSONDict
            The created post as returned by the Spond API, including its new
            `id`.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}posts"
        data: JSONDict = {
            "type": "PLAIN",
            "groupId": group_id,
            "visibility": "ALL",
            "commentsDisabled": comments_disabled,
            "attachments": [],
            "title": title,
            "body": body,
            "media": [],
        }
        return await self._post_authenticated(url, data)

    @_SpondBase.require_authentication
    async def create_poll(
        self,
        group_id: str,
        question: str,
        options: list[str],
        due: datetime,
        description: str = "",
        multiple_choice: bool = False,
        hide_votes: bool = False,
        comments_disabled: bool = False,
    ) -> JSONDict:
        """Publish a new poll on a group wall.

        The poll is visible to all members of the group, and members are
        notified as they would be for a poll created in the Spond app.

        Parameters
        ----------
        group_id : str
            UID of the group whose wall to post on.
        question : str
            The question to ask.
        options : list[str]
            The answers to choose from.
        due : datetime
            Deadline for voting. Must be timezone-aware.
        description : str, optional
            More details about the question.
        multiple_choice : bool, optional
            Let members vote for more than one option. Defaults to False.
        hide_votes : bool, optional
            Hide the votes from ordinary members. Defaults to False.
        comments_disabled : bool, optional
            Prevent members from commenting on the poll. Defaults to False.

        Returns
        -------
        JSONDict
            The created post as returned by the Spond API, including its new
            `id`. The poll itself is in `poll`.

        Raises
        ------
        ValueError
            Raised when `due` is timezone-naive, or when the request to the
            API fails.
        """
        if due.utcoffset() is None:
            raise ValueError("`due` must be a timezone-aware datetime.")

        data: JSONDict = {
            "type": "POLL",
            "groupId": group_id,
            "commentsDisabled": comments_disabled,
            "poll": {
                "type": "TEXT",
                "question": question,
                "description": description,
                "options": [{"text": option} for option in options],
                "dueBy": self._to_api_timestamp(due),
                "multipleChoice": multiple_choice,
                "hideVotes": hide_votes,
            },
        }
        return await self._post_authenticated(f"{self.api_url}posts", data)

    @_SpondBase.require_authentication
    async def create_post_comment(self, post_id: str, text: str) -> JSONDict:
        """Add a comment to a group wall post.

        Parameters
        ----------
        post_id : str
            UID of the post to comment on, e.g. an `id` from `get_posts()` or
            `create_post()`.
        text : str
            Comment text.

        Returns
        -------
        JSONDict
            The created comment as returned by the Spond API, with keys `id`,
            `fromProfileId`, `timestamp`, `text` and `reactions`.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}posts/{post_id}/comments"
        data: JSONDict = {"text": text, "notifications": {"mentions": []}}
        return await self._post_authenticated(url, data)

    async def _post_authenticated(self, url: str, data: JSONDict) -> JSONDict:
        """POST `data` as JSON to `url` and return the decoded response.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        async with self._request("post", url, json=data) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def get_messages(self, max_chats: int = 100) -> list[JSONDict]:
        """Retrieve recent chats (one-to-one and group conversations).

        "Chats" here refers to the in-app direct/group messaging feature, not
        comments on events or posts. Uses Spond's separate chat-server host
        and chat token (handled internally by `_login_chat`).

        The full response is cached on `self.messages`.

        Parameters
        ----------
        max_chats : int, optional
            Maximum number of chats to return. Defaults to 100 for performance.
            Uses the `max` API parameter.

        Returns
        -------
        list[JSONDict]
            A list of chat objects ordered by most recent activity. Empty if
            the account has no chats.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        if not self._auth:
            await self._login_chat()
        url = f"{self._chat_url}/chats/"
        async with self._request(
            "get",
            url,
            headers={"auth": self._auth},  # type: ignore[dict-item]
            params={"max": str(max_chats)},
        ) as r:
            self.messages = await r.json()
        return self.messages

    @_SpondBase.require_authentication
    async def _continue_chat(self, chat_id: str, text: str) -> JSONDict:
        """Append a text message to an existing chat thread.

        Internal helper used by `send_message` when called with `chat_id`.
        Performs the lazy chat-server login (`_login_chat`) on first use.

        Parameters
        ----------
        chat_id : str
            Identifier of the existing chat to continue.
        text : str
            Message body to send.

        Returns
        -------
        JSONDict
            The Spond API response for the send operation.
        """
        if not self._auth:
            await self._login_chat()
        url = f"{self._chat_url}/messages"
        data = {"chatId": chat_id, "text": text, "type": "TEXT"}
        async with self._request(
            "post",
            url,
            json=data,
            headers={"auth": self._auth},  # type: ignore[dict-item]
        ) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def send_message(
        self,
        text: str,
        user: str | None = None,
        group_uid: str | None = None,
        chat_id: str | None = None,
    ) -> JSONDict:
        """Send a chat message, either continuing an existing thread or
        starting a new one.

        Two calling patterns:

        - **Continue an existing chat**: pass `chat_id` (the recipient and
          group context are inferred from the existing thread). `user` and
          `group_uid` are ignored.
        - **Start a new chat**: pass both `user` (the recipient) and
          `group_uid` (the group context the chat belongs to). The user is
          resolved via `get_person()` to find the underlying profile id.

        Parameters
        ----------
        text : str
            Message body to send.
        user : str, optional
            Recipient identifier when starting a new chat. Accepts the same
            forms as `get_person()`: member id, email, full name, or
            profile id. Required when `chat_id` is not given.
        group_uid : str, optional
            UID of the group that scopes the new chat. Required when `chat_id`
            is not given.
        chat_id : str, optional
            Identifier of an existing chat to continue. When provided,
            `user` and `group_uid` are not consulted.

        Returns
        -------
        JSONDict
            The Spond API response for the send operation.

        Raises
        ------
        ValueError
            Neither `chat_id` nor both of `user`/`group_uid` were supplied —
            the call has no way to identify the target chat — or the request
            to the API failed.
        KeyError
            `user` was given but doesn't match any member or guardian in any
            of the authenticated user's groups (propagated from
            `get_person`).
        """
        if self._auth is None:
            await self._login_chat()

        if chat_id is not None:
            return await self._continue_chat(chat_id, text)
        if group_uid is None or user is None:
            raise ValueError(
                "send_message requires either chat_id (to continue an existing "
                "chat) or both user and group_uid (to start a new one)."
            )

        user_obj = await self.get_person(user)
        user_uid = user_obj["profile"]["id"]
        url = f"{self._chat_url}/messages"
        data = {
            "text": text,
            "type": "TEXT",
            "recipient": user_uid,
            "groupId": group_uid,
        }
        async with self._request(
            "post",
            url,
            json=data,
            headers={"auth": self._auth},  # type: ignore[dict-item]
        ) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def get_events(
        self,
        group_id: str | None = None,
        subgroup_id: str | None = None,
        include_scheduled: bool = False,
        include_hidden: bool = False,
        max_end: datetime | None = None,
        min_end: datetime | None = None,
        max_start: datetime | None = None,
        min_start: datetime | None = None,
        max_events: int = 100,
    ) -> list[JSONDict]:
        """Retrieve events visible to the authenticated user.

        Filters can narrow by group/subgroup, by start/end timestamp window,
        and by visibility (scheduled, hidden). The full response is cached on
        `self.events`.

        Note: `get_event(uid)` looks up events via this method's cache, so
        it inherits these defaults — an event that doesn't appear in the
        first `max_events` results or is excluded by `include_scheduled=False`
        is unreachable through `get_event()`. If you need broader visibility,
        call this method directly with appropriate filters.

        Parameters
        ----------
        group_id : str, optional
            Restrict to events belonging to this group. Uses `groupId` API
            parameter.
        subgroup_id : str, optional
            Restrict to events within this subgroup. Uses `subGroupId` API
            parameter.
        include_scheduled : bool, optional
            Include scheduled events (events whose invitations are queued to be
            sent in the future).
            Defaults to False for performance reasons.
            Uses `scheduled` API parameter.
        include_hidden : bool, optional
            Include hidden events.
            Uses `includeHidden` API parameter.
            'includeHidden' filter is only available inside a group.
        max_end : datetime, optional
            Only include events which end before or at this datetime.
            Uses `maxEndTimestamp` API parameter; relates to `endTimestamp` event
            attribute.
        min_end : datetime, optional
            Only include events which end after or at this datetime.
            Uses `minEndTimestamp` API parameter; relates to `endTimestamp` event
            attribute.
        max_start : datetime, optional
            Only include events which start before or at this datetime.
            Uses `maxStartTimestamp` API parameter; relates to `startTimestamp` event
            attribute.
        min_start : datetime, optional
            Only include events which start after or at this datetime.
            Uses `minStartTimestamp` API parameter; relates to `startTimestamp` event
            attribute.
        max_events : int, optional
            Set a limit on the number of events returned.
            For performance reasons, defaults to 100.
            Uses `max` API parameter.

        Returns
        -------
        list[JSONDict]
            A list of events, each represented as a dictionary. Empty if no
            events are available.

        Raises
        ------
        ValueError
            Raised when the request to the API fails. This occurs if the response
            status code indicates an error (e.g., 4xx or 5xx). The error message
            includes the HTTP status code and the response body for debugging purposes.
        """
        url = f"{self.api_url}sponds/"
        params = {
            "max": str(max_events),
            "scheduled": str(include_scheduled),
        }
        if max_end:
            params["maxEndTimestamp"] = max_end.strftime(self._DT_FORMAT)
        if max_start:
            params["maxStartTimestamp"] = max_start.strftime(self._DT_FORMAT)
        if min_end:
            params["minEndTimestamp"] = min_end.strftime(self._DT_FORMAT)
        if min_start:
            params["minStartTimestamp"] = min_start.strftime(self._DT_FORMAT)
        if group_id:
            params["groupId"] = group_id
        if subgroup_id:
            params["subGroupId"] = subgroup_id
        if include_hidden:
            params["includeHidden"] = "true"

        async with self._request("get", url, params=params) as r:
            self.events = await r.json()
            return self.events

    async def get_event(self, uid: str) -> JSONDict:
        """Look up a single event by its unique id.

        Fetches the event directly from the API, so any event the account can
        see is reachable, including scheduled events and those outside
        `get_events()`'s default `max_events` window. Does not read or update
        `self.events`.

        Parameters
        ----------
        uid : str
            UID of the event.

        Returns
        -------
        JSONDict
            The event's details, with the same shape as elements returned by
            `get_events()`.

        Raises
        ------
        KeyError
            If `uid` is blank or no event with that id exists.
        ValueError
            If the API returns any other error.
        """
        return await self._get_entity(self._EVENT, uid)

    @_SpondBase.require_authentication
    async def create_event(
        self,
        group_id: str,
        heading: str,
        start: datetime,
        end: datetime | None = None,
        description: str = "",
        member_ids: list[str] | None = None,
        invite_all: bool = False,
        comments_disabled: bool = False,
    ) -> JSONDict:
        """Create a new event in a group.

        Nobody is invited unless `member_ids` or `invite_all` is given.
        Invitations are sent immediately, and the authenticated user is set as
        the event's organiser.

        Parameters
        ----------
        group_id : str
            UID of the group the event belongs to.
        heading : str
            Event title.
        start : datetime
            Start time. Must be timezone-aware, so the time sent to Spond is
            unambiguous.
        end : datetime, optional
            End time. Must be timezone-aware. If omitted, the event is
            open-ended.
        description : str, optional
            Event description.
        member_ids : list[str], optional
            Member ids to invite (as in `group["members"][i]["id"]`). Cannot
            be combined with `invite_all`.
        invite_all : bool, optional
            Invite every member of the group. Defaults to False.
        comments_disabled : bool, optional
            Prevent invitees from commenting on the event. Defaults to False.

        Returns
        -------
        JSONDict
            The created event as returned by the Spond API, including its new
            `id`.

        Raises
        ------
        ValueError
            Raised when `start` or `end` is timezone-naive, when both
            `member_ids` and `invite_all` are given, or when the request to
            the API fails.
        KeyError
            Raised when `invite_all` is set and no group with `group_id` is
            found.
        """
        for name, value in (("start", start), ("end", end)):
            if value is not None and value.utcoffset() is None:
                raise ValueError(f"`{name}` must be a timezone-aware datetime.")

        if invite_all and member_ids is not None:
            raise ValueError("Use either `member_ids` or `invite_all`, not both.")

        if invite_all:
            # Refresh the cache, so recently added members are invited too.
            await self.get_groups()
            group = await self.get_group(group_id)
            invited_ids = [member["id"] for member in group["members"]]
        elif member_ids is not None:
            invited_ids = member_ids
        else:
            invited_ids = []

        profile = self.profile or await self.get_profile()

        data: JSONDict = {
            "heading": heading,
            "description": description,
            "spondType": "event",
            "type": "EVENT",
            "startTimestamp": self._to_api_timestamp(start),
            "openEnded": end is None,
            "commentsDisabled": comments_disabled,
            "maxAccepted": 0,
            "rsvpDate": None,
            "location": None,
            "owners": [{"id": profile["id"]}],
            "visibility": "INVITEES",
            "participantsHidden": False,
            "autoReminderType": "DISABLED",
            "matchInfo": None,
            "autoAccept": False,
            "attachments": [],
            "tasks": {"openTasks": [], "assignedTasks": []},
            "recipients": {
                "groupMembers": invited_ids,
                "group": {"id": group_id},
            },
        }
        if end is not None:
            data["endTimestamp"] = self._to_api_timestamp(end)

        return await self._post_authenticated(f"{self.api_url}sponds", data)

    @staticmethod
    def _to_api_timestamp(value: datetime) -> str:
        """Format a timezone-aware datetime as a UTC timestamp for the API,
        e.g. `2026-11-16T15:00:00.000Z`."""
        utc = value.astimezone(UTC)
        return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"

    @_SpondBase.require_authentication
    async def invite_to_event(
        self,
        uid: str,
        member_ids: list[str] | None = None,
        invite_all: bool = False,
    ) -> JSONDict:
        """Invite group members to an existing event.

        Invitations are sent immediately. Members who are already invited stay
        invited. Use either `member_ids` or `invite_all`.

        Spond accepts members who can't respond to events (`respondent` is
        False in the group's member list), but does not invite them. Check
        `responses` in the returned event to see who is invited.

        Parameters
        ----------
        uid : str
            UID of the event.
        member_ids : list[str], optional
            Member ids to invite (as in `group["members"][i]["id"]`).
        invite_all : bool, optional
            Invite every member of the event's group. Defaults to False.

        Returns
        -------
        JSONDict
            The updated event as returned by the Spond API.

        Raises
        ------
        ValueError
            Raised when neither or both of `member_ids` and `invite_all` are
            given, when a member is not in the event's group, or when the
            request to the API fails.
        KeyError
            Raised when no event with the given id is found.
        """
        if invite_all == (member_ids is not None):
            raise ValueError("Use either `member_ids` or `invite_all`.")

        event = await self.get_event(uid)
        recipients = event["recipients"]
        group = recipients["group"]
        group_member_ids = [member["id"] for member in group["members"]]

        new_ids = group_member_ids if member_ids is None else member_ids

        unknown_ids = [id_ for id_ in new_ids if id_ not in group_member_ids]
        if unknown_ids:
            raise ValueError(f"Not members of the event's group: {unknown_ids}")

        # The web client sends the full list of invitees, not only the new ones.
        invited_ids = self._invited_ids(event)
        data: JSONDict = {
            "profiles": recipients.get("profiles", []),
            "group": {
                "id": group["id"],
                "subGroups": [{"id": sub["id"]} for sub in group.get("subGroups", [])],
            },
            "groupMembers": [
                id_ for id_ in group_member_ids if id_ in invited_ids or id_ in new_ids
            ],
        }
        return await self._post_authenticated(
            f"{self.api_url}sponds/{uid}/recipients", data
        )

    @staticmethod
    def _invited_ids(event: JSONDict) -> set[str]:
        """Return the ids of everyone invited to `event`, whatever they answered."""
        responses = event["responses"]
        return {
            *responses["acceptedIds"],
            *responses["declinedIds"],
            *responses["unansweredIds"],
            *responses["waitinglistIds"],
            *responses["unconfirmedIds"],
        }

    @_SpondBase.require_authentication
    async def update_event(self, uid: str, updates: JSONDict) -> JSONDict:
        """Update an existing event by merging changes into the current state.

        The implementation fetches the event via `_get_entity()`, copies the
        fields present in `_EVENT_TEMPLATE` from the existing event as the
        base, then overlays any keys provided in `updates`. The merged event
        is POSTed back to `sponds/{uid}`.

        Parameters
        ----------
        uid : str
            UID of the event to update.
        updates : JSONDict
            Mapping of keys to new values. Fields that are left out, or set
            to `None`, keep their current value. Use an empty value such as
            `""` or `[]` to clear a field. Example:

            ```python
            await s.update_event(uid, {"description": "New description"})
            ```

        Returns
        -------
        JSONDict
            The Spond API response from the POST — the updated event as
            persisted server-side.

        Raises
        ------
        ValueError
            Raised when `updates` has a key that can't be updated, or when
            the request to the API fails. Use `invite_to_event()` to add
            recipients.
        KeyError
            Raised when no event with the given id is found.
        """
        if "recipients" in updates:
            raise ValueError("Use `invite_to_event()` to add recipients.")
        unknown_keys = sorted(set(updates) - set(self._EVENT_TEMPLATE))
        if unknown_keys:
            raise ValueError(f"These keys can't be updated: {unknown_keys}")

        event = await self._get_entity(self._EVENT, uid)
        url = f"{self.api_url}sponds/{uid}"

        base_event = self._EVENT_TEMPLATE.copy()
        for key in base_event:
            if updates.get(key) is not None:
                base_event[key] = updates[key]
            elif event.get(key) is not None:
                base_event[key] = event[key]

        async with self._request("post", url, json=base_event) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def get_event_attendance_xlsx(self, uid: str) -> bytes:
        """Download the attendance report for an event as XLSX bytes.

        Thin wrapper around Spond's own "Export attendance history" feature
        in the web UI. The columns and format are determined by Spond, not by
        this library — for example, the export does not include member ids.
        For a customisable CSV alternative built from `get_event()` data,
        see `examples/attendance.py`.

        Parameters
        ----------
        uid : str
            UID of the event whose attendance report to fetch.

        Returns
        -------
        bytes
            Raw XLSX file contents. Typically written directly to disk:

            ```python
            import pathlib

            data = await s.get_event_attendance_xlsx(uid)
            pathlib.Path(f"{uid}.xlsx").write_bytes(data)
            ```

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}sponds/{uid}/export"
        async with self._request("get", url) as r:
            return await r.read()

    @_SpondBase.require_authentication
    async def get_lineups(self, uid: str) -> list[JSONDict]:
        """Retrieve the line-ups set for a match event.

        Line-ups are created in the Spond mobile app. The web client does not
        render them, but the data is returned by the same consumer API and
        needs no special headers or client identification.

        Each line-up carries `visibility: "HOSTS_AND_ADMINS_ONLY"`, indicating
        that line-ups are readable only by an event's hosts and admins.

        Parameters
        ----------
        uid : str
            UID of the event whose line-ups to fetch.

        Returns
        -------
        list[JSONDict]
            One dict per line-up; an event may hold several. Each contains
            `id`, `spondId`, `name`, `activityType`, `visibility`, `players`
            and `substitutes`. Empty list if no line-up has been set.

            Entries in `players` always carry normalised pitch coordinates
            `x` and `y` in the range 0.0-1.0, where `y` runs from the
            opponent's goal at 0.0 to the team's own goal at 1.0.

            A slot with a player assigned to it also carries a `membershipId`
            (matching a member `id` from `get_groups()`) and a `playerName`.
            Both are optional: an unfilled slot in the formation omits
            `membershipId` entirely, and its `playerName` is an empty string
            or absent. `substitutes` entries carry `membershipId` and
            `playerName` on the same optional basis, without coordinates.

            `formationId` is present only when a formation template was
            applied, and absent when the players were positioned freely.
            Where present, resolve it against `get_formations()`.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}sponds/{uid}/lineups"
        async with self._request("get", url) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def get_formations(self) -> list[JSONDict]:
        """Retrieve Spond's catalogue of formation templates.

        A static reference list, identical for all groups, used to resolve the
        `formationId` from `get_lineups()` to a readable formation name. The
        full response is cached on `self.formations`.

        Returns
        -------
        list[JSONDict]
            One dict per formation, each with `id`, `name` (e.g. `"4-4-2"`),
            `teamSize`, and a `positions` list of `{name, x, y}` holding the
            template's default coordinates.

            Note that each position's `name` is a localisation key such as
            `"lineup_football_goalkeeper"`, not a display string.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}lineups/formations"
        async with self._request("get", url) as r:
            self.formations = await r.json()
            return self.formations

    @_SpondBase.require_authentication
    async def change_response(self, uid: str, user: str, payload: JSONDict) -> JSONDict:
        """Update a single member's response (accept/decline) for an event.

        Useful for managing attendance on someone else's behalf (e.g. a coach
        accepting on behalf of a player who can't reach the app). The caller
        must have permission on the event.

        Parameters
        ----------
        uid : str
            UID of the event.
        user : str
            UID of the member whose response to change. Note: this is the
            *member's* id (as seen in `group["members"][i]["id"]`), not the
            authenticated user's id.
        payload : JSONDict
            The response body. Common shapes:

            - `{"accepted": "true"}` — accept the invitation
            - `{"accepted": "false"}` — decline (Spond may also accept a
              `"declineMessage"` field with a reason)

        Returns
        -------
        JSONDict
            The event's `responses` object with the updated id lists
            (`acceptedIds`, `declinedIds`, `unansweredIds`, etc.).

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}sponds/{uid}/responses/{user}"
        async with self._request("put", url, json=payload) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def _get_entity(self, entity_type: str, uid: str) -> JSONDict:
        """Internal lookup helper shared by `get_event` and `get_group`.

        Events are fetched directly by uid. Groups are looked up in
        `self.groups`, triggering a fetch via `get_groups()` if the cache is
        empty, then linearly scanned for a matching `id`. Raises `KeyError`
        when nothing matches, also when the account has no groups.

        Parameters
        ----------
        entity_type : str
            One of `self._EVENT` (`"event"`) or `self._GROUP` (`"group"`).
        uid : str
            UID of the entity to find.

        Returns
        -------
        JSONDict
            The matching entity dict.

        Raises
        ------
        KeyError
            No entity with that id was found.
        ValueError
            The event fetch failed with a non-404 API error.
        NotImplementedError
            `entity_type` is something other than `"event"` or `"group"`.
        """
        if entity_type == self._EVENT:
            # Direct fetch by uid, so this is not constrained by
            # `get_events()`'s default `max_events` cap or its
            # `include_scheduled=False` filter.
            return await self._fetch_event_by_uid(uid)
        if entity_type == self._GROUP:
            if not self.groups:
                await self.get_groups()
            entities = self.groups
        else:
            errmsg = f"Entity type '{entity_type}' is not supported."
            raise NotImplementedError(errmsg)

        errmsg = f"No {entity_type} with id='{uid}'."
        if not entities:
            raise KeyError(errmsg)

        for entity in entities:
            if entity["id"] == uid:
                return entity
        raise KeyError(errmsg)

    async def _fetch_event_by_uid(self, uid: str) -> JSONDict:
        """Fetch a single event from the singular endpoint.

        `includeComments=true` makes the response shape match a list-endpoint
        element (the singular endpoint otherwise omits the `comments` field).
        """
        if not uid:
            # `sponds/` with no uid is the list endpoint.
            raise KeyError(f"No event with id='{uid}'.")
        url = f"{self.api_url}sponds/{uid}"
        params = {"includeComments": "true"}
        async with self.clientsession.get(
            url, headers=self.auth_headers, params=params
        ) as r:
            if r.status == 404:
                raise KeyError(f"No event with id='{uid}'.")
            await self._raise_if_failed(r)
            return await r.json()

    @_SpondBase.require_authentication
    async def update_member(self, group_id: str, member: JSONDict) -> JSONDict:
        """Update member details.

        Subject to authenticated user's access permissions.

        First get the member data with either get_groups() or get_person(),
        modify some values then write back with this method.

        Parameters
        ----------
        group_id : str
            Group ID of the member
        member : JSONDict
            Member data to update

        Returns
        -------
        JSONDict
            The updated member data as returned by the Spond API.

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """

        url = f"{self.api_url}group/{group_id}/member"
        async with self._request("post", url, json=member) as r:
            return await r.json()

    @_SpondBase.require_authentication
    async def get_members_xlsx(self, group_id: str) -> bytes:
        """Get Excel spreadsheet with member details

        An Excel spreadsheet with all member data can be downloaded from the Spond website.
        This fetches that same Excel file.

        Parameters
        ----------
        group_id : str
            Group ID of the members

        Returns:
        -------
            bytes: XLSX binary data

        Raises
        ------
        ValueError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}group/{group_id}/exportMembers"
        async with self._request("get", url) as r:
            return await r.read()
