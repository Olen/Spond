"""Events and matches."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Self

from pydantic import Field, PrivateAttr

from . import JSONDict, SpondError
from ._model import MillisecondTimestamp, SpondModel, Timestamp
from ._saveable import SaveableModel
from .comment import Comment
from .group import Subgroup
from .lineup import Lineup
from .media import Attachment
from .person import RecipientMember

if TYPE_CHECKING:
    from .spond import Spond


class Location(SpondModel):
    """Where an event takes place."""

    uid: str | None = Field(default=None, alias="id")
    feature: str | None = None
    """Name of the place."""
    address: str | None = None
    postal_code: str | None = None
    locality: str | None = None
    country: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class Owner(SpondModel):
    """An organiser of an event."""

    uid: str = Field(alias="id")
    """The `uid` of the organiser's account, as in `Person.profile`."""
    response: str | None = None
    first_name: str = ""
    last_name: str = ""
    email: str | None = None
    phone_number: str | None = None

    def __str__(self) -> str:
        return f"Owner(uid={self.uid!r})"


class DeclineMessage(SpondModel):
    """A reason for declining an event."""

    message: str = ""
    profile_uid: str | None = Field(default=None, alias="profileId")
    """The `uid` of the account that wrote it, as in `Person.profile`."""

    def __str__(self) -> str:
        return f"DeclineMessage(profile_uid={self.profile_uid!r})"


class Responses(SpondModel):
    """Who is invited to an event, by what they have answered.

    The lists have the `uid`s of members.
    """

    accepted_uids: list[str] = Field(default_factory=list, alias="acceptedIds")
    declined_uids: list[str] = Field(default_factory=list, alias="declinedIds")
    unanswered_uids: list[str] = Field(default_factory=list, alias="unansweredIds")
    waiting_list_uids: list[str] = Field(default_factory=list, alias="waitinglistIds")
    unconfirmed_uids: list[str] = Field(default_factory=list, alias="unconfirmedIds")
    decline_messages: dict[str, DeclineMessage] = Field(default_factory=dict)
    """Reasons for declining. Look up the `uid` of a member."""
    registered_attendance: dict[str, str] = Field(default_factory=dict)
    """`"ATTENDED"` or `"ABSENT"`, if the hosts have registered who came. Look up
    the `uid` of a member."""

    def __str__(self) -> str:
        return (
            f"Responses(accepted={len(self.accepted_uids)}, "
            f"declined={len(self.declined_uids)}, "
            f"unanswered={len(self.unanswered_uids)}, "
            f"waiting_list={len(self.waiting_list_uids)}, "
            f"unconfirmed={len(self.unconfirmed_uids)})"
        )

    @property
    def all_uids(self) -> list[str]:
        """Everyone who is invited, whatever they have answered."""
        return [
            *self.accepted_uids,
            *self.declined_uids,
            *self.unanswered_uids,
            *self.waiting_list_uids,
            *self.unconfirmed_uids,
        ]


class TaskPerson(SpondModel):
    """Someone who has been asked to do a task."""

    uid: str = Field(alias="id")


class Task(SpondModel):
    """Something to do at an event."""

    uid: str = Field(alias="id")
    type: str = ""
    """`"OPEN"` for tasks anyone can take, or `"ASSIGNED"`."""
    name: str = ""
    description: str = ""
    adults_only: bool = False
    limit: int | None = None
    """How many can take the task. None if there is no limit."""
    remaining: int | None = None
    """How many are still needed."""
    accepted: list[TaskPerson] = Field(default_factory=list)
    declined: list[TaskPerson] = Field(default_factory=list)
    unanswered: list[TaskPerson] = Field(default_factory=list)


class Tasks(SpondModel):
    """The tasks for an event."""

    open_tasks: list[Task] = Field(default_factory=list)
    """Tasks that anyone can take."""
    assigned_tasks: list[Task] = Field(default_factory=list)
    """Tasks given to someone."""


class RecipientGroup(SpondModel):
    """The group an event belongs to. Use `Spond.get_group()` for all the details."""

    uid: str = Field(alias="id")
    name: str = ""
    activity: str | None = None
    image_url: str | None = None
    subgroups: list[Subgroup] = Field(default_factory=list, alias="subGroups")
    members: list[RecipientMember] = Field(default_factory=list)
    """Everyone in the group, also those who are not invited."""

    def __str__(self) -> str:
        return f"RecipientGroup(uid={self.uid!r}, name={self.name!r})"


class RecipientPerson(SpondModel):
    """A guardian, or someone from outside the group."""

    uid: str = Field(alias="id")
    profile_uid: str | None = Field(default=None, alias="profileId")
    first_name: str = ""
    last_name: str = ""
    email: str | None = None
    phone_number: str | None = None
    image_url: str | None = None

    def __str__(self) -> str:
        return f"RecipientPerson(uid={self.uid!r})"


class Recipients(SpondModel):
    """The people an event can reach. `Event.responses` has those who are invited."""

    group: RecipientGroup | None = None
    guardians: list[RecipientPerson] = Field(default_factory=list)
    profiles: list[RecipientPerson] = Field(default_factory=list)
    """People from outside the group."""

    def __str__(self) -> str:
        return f"Recipients(group={self.group})"

    def _connect(self, client: Spond) -> None:
        if self.group is not None:
            for member in self.group.members:
                member._connect_to_group(client, self.group.uid)


class Event(SaveableModel):
    """An event. Matches are a `Match`, which is also an `Event`.

    Change the fields you want, and call `save()`:

    ```python
    event = await s.get_event(uid)
    event.heading = "New heading"
    event.start_time += timedelta(hours=1)
    await event.save()
    ```

    `update()` does the same in one line. Use `None` or an empty value to clear a
    field. Fields that can't be changed raise an error when you set them. The
    methods below change who is invited and what they have answered.
    """

    _KEPT_ON_SAVE: ClassVar[frozenset[str]] = frozenset(
        {"responses", "raw_recipients", "comments"}
    )

    _recipients: Recipients | None = PrivateAttr(default=None)

    uid: str = Field(alias="id", frozen=True)
    heading: str = ""
    """Spond replaces this with the names of the teams when the teams of a match
    change."""
    description: str = ""
    type: str = Field(default="", frozen=True)
    """For example `"EVENT"`, `"RECURRING"` or `"AVAILABILITY"`."""
    start_time: Timestamp | None = Field(default=None, alias="startTimestamp")
    end_time: Timestamp | None = Field(default=None, alias="endTimestamp")
    open_ended: bool = False
    """The event has no end time. Spond may still set `end_time`."""
    meetup_prior: int = 0
    """Minutes from meeting to start. 0 if there is no separate time to meet."""
    meetup_time: Timestamp | None = Field(
        default=None, alias="meetupTimestamp", frozen=True
    )
    """When to meet. Change it with `meetup_prior`."""
    location: Location | None = None

    responses: Responses = Field(default_factory=Responses, frozen=True)
    """Change it with `invite()` and `change_response()`."""
    raw_recipients: JSONDict = Field(
        default_factory=dict, alias="recipients", frozen=True
    )
    """What Spond sent about the recipients. Use `recipients` instead."""
    owners: list[Owner] = Field(default_factory=list)
    creator_uid: str | None = Field(default=None, alias="creatorId", frozen=True)
    behalf_of_uids: list[str] = Field(
        default_factory=list, alias="behalfOfIds", frozen=True
    )
    """Members that the logged in user can answer for."""
    max_accepted: int = 0
    """How many can accept before the rest go on the waiting list. 0 is no limit."""
    rsvp_date: Timestamp | None = None
    """Deadline for answering."""
    invite_time: Timestamp | None = Field(default=None, frozen=True)
    """When the invitations are sent, if that is later."""
    auto_accept: bool = False
    auto_reminder_type: str = "DISABLED"

    comments: list[Comment] = Field(default_factory=list, frozen=True)
    comments_disabled: bool = False
    attachments: list[Attachment] = Field(default_factory=list)
    tasks: Tasks = Field(default_factory=Tasks, frozen=True)
    """Add one with `add_task()`."""

    cancelled: bool = Field(default=False, frozen=True)
    """Cancel an event with `cancel()`."""
    cancelled_reason: str | None = Field(default=None, frozen=True)
    expired: bool = Field(default=False, frozen=True)
    hidden: bool = Field(default=False, frozen=True)
    muted: bool = Field(default=False, frozen=True)
    registered: bool = Field(default=False, frozen=True)
    visibility: str | None = None
    participants_hidden: bool = False

    match_event: bool = Field(default=False, frozen=True)
    series_uid: str | None = Field(default=None, alias="seriesId", frozen=True)
    series_ordinal: int | None = Field(default=None, frozen=True)
    modified_from_series: bool = Field(default=False, frozen=True)
    created_time: Timestamp | None = Field(default=None, frozen=True)
    updated: MillisecondTimestamp | None = Field(default=None, frozen=True)

    @property
    def group_uid(self) -> str | None:
        """The `uid` of the group the event belongs to."""
        group = self.raw_recipients.get("group")
        return group.get("id") if isinstance(group, dict) else None

    @property
    def recipients(self) -> Recipients:
        """The group and its members. See `responses` for who is invited."""
        # Created when needed, since every event has the whole group.
        if self._recipients is None:
            self._recipients = Recipients.from_api(self.raw_recipients)
            if self._client is not None:
                self._recipients._connect(self._client)
        return self._recipients

    @property
    def url(self) -> str:
        """Address of the event in the web client."""
        return f"https://spond.com/client/sponds/{self.uid}/"

    def __str__(self) -> str:
        return (
            f"{type(self).__name__}(uid={self.uid!r}, heading={self.heading!r}, "
            f"start_time={self.start_time})"
        )

    async def refresh(self) -> None:
        """Fetch the event again. Changes that are not saved are lost.

        Raises
        ------
        EventNotFoundError
            The event no longer exists.
        SpondAPIError
            The request failed.
        """
        current = await self._connected_client.get_event(self.uid)
        self._take_over(current, keep=set())
        self._saved = current._saved

    async def invite(
        self, member_uids: list[str] | None = None, invite_all: bool = False
    ) -> None:
        """Invite group members to the event.

        Invitations are sent immediately. Members who are already invited stay
        invited. Use either `member_uids` or `invite_all`.

        Spond doesn't invite members who can't answer events
        (`Member.respondent` is False), and doesn't say so. Check `responses`
        afterwards to see who is invited.

        Spond only accepts the full list of invitees. Overlapping calls on this
        object wait for each other, but if someone else invites members at the
        same moment, one of the invitations can be lost.

        Parameters
        ----------
        member_uids : list[str], optional
            The `uid`s of the members to invite.
        invite_all : bool, optional
            Invite every member of the event's group. Defaults to False.

        Raises
        ------
        ValueError
            Neither or both of `member_uids` and `invite_all` are given, or a
            member is not in the event's group.
        SpondAPIError
            The request failed.
        SpondError
            It is unclear who is already invited, see `UnexpectedValueWarning`.
        """
        if invite_all and member_uids is not None:
            raise ValueError("Use either `member_uids` or `invite_all`, not both.")
        if not invite_all and member_uids is None:
            raise ValueError("Use either `member_uids` or `invite_all`.")

        async with self._lock:
            await self._send_invitations(member_uids)

    async def _send_invitations(self, member_uids: list[str] | None) -> None:
        """Invite the members, or the whole group if `member_uids` is None."""
        client = self._connected_client
        current = await client.get_event(self.uid)
        group = current.recipients.group
        if group is None or not group.members or current._has_unclear_invitees():
            raise SpondError(
                "Can't invite, since it is unclear who is already invited."
            )
        group_member_uids = [member.uid for member in group.members]
        new_uids = group_member_uids if member_uids is None else member_uids

        unknown_uids = [uid for uid in new_uids if uid not in group_member_uids]
        if unknown_uids:
            raise ValueError(f"Not members of the event's group: {unknown_uids}")

        # The web client sends the full list of invitees, not only the new ones.
        wanted = {*current.responses.all_uids, *new_uids}
        profiles = [
            profile.model_dump(mode="json", exclude_unset=True)
            for profile in current.recipients.profiles
        ]
        data: JSONDict = {
            "profiles": profiles,
            "group": {
                "id": group.uid,
                "subGroups": [{"id": subgroup.uid} for subgroup in group.subgroups],
            },
            "groupMembers": [uid for uid in group_member_uids if uid in wanted],
        }
        url = client._url("sponds", self.uid, "recipients")
        async with client._request("post", url, json=data) as r:
            updated = type(self).from_api(await r.json())
        self._set("responses", updated.responses)

    async def change_response(
        self, member_uid: str, accepted: bool, decline_message: str = ""
    ) -> None:
        """Accept or decline the event for a member.

        Parameters
        ----------
        member_uid : str
            The `uid` of the member.
        accepted : bool
            True to accept, False to decline.
        decline_message : str, optional
            The reason for declining.

        Raises
        ------
        ValueError
            There is a `decline_message`, but the event is accepted.
        SpondAPIError
            The request failed, for example because the member is not invited.
        """
        if accepted and decline_message:
            raise ValueError("`decline_message` is only for declining.")

        data = {"accepted": "true" if accepted else "false"}
        if decline_message:
            data["declineMessage"] = decline_message

        client = self._connected_client
        url = client._url("sponds", self.uid, "responses", member_uid)
        async with client._request("put", url, json=data) as r:
            self._set("responses", Responses.from_api(await r.json()))

    async def add_task(
        self,
        name: str,
        description: str = "",
        limit: int | None = None,
        adults_only: bool = False,
    ) -> None:
        """Add a task that anyone can take. It is also added to `tasks`.

        Tasks can only be changed or removed in the Spond app.

        Parameters
        ----------
        name : str
            What to do, for example `"Bring a cake"`.
        description : str, optional
            More details.
        limit : int, optional
            How many can take the task. Defaults to no limit.
        adults_only : bool, optional
            Only adults can take the task. Defaults to False.

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        task: JSONDict = {
            "type": "OPEN",
            "name": name,
            "description": description,
            "adultsOnly": adults_only,
        }
        if limit is not None:
            task["limit"] = limit

        # Tasks that are left out are not removed.
        changes = {"tasks": {"openTasks": [task], "assignedTasks": []}}
        reply = await self._send_changes(self._connected_client, changes)
        self._set("tasks", type(self).from_api(reply).tasks)

    async def cancel(self, notify: bool = False, reason: str = "") -> None:
        """Cancel the event.

        The event still exists, with `cancelled` set, but can't be changed
        any more.

        Parameters
        ----------
        notify : bool, optional
            Tell the invited members about it. Defaults to False.
        reason : str, optional
            Message to the members. Needs `notify`.

        Raises
        ------
        ValueError
            There is a `reason`, but `notify` is not set.
        SpondAPIError
            The request failed.
        """
        if reason and not notify:
            raise ValueError("`reason` needs `notify=True`.")

        params = {"quiet": "false" if notify else "true"}
        if reason:
            params["reason"] = reason

        client = self._connected_client
        url = client._url("sponds", self.uid)
        async with client._request("delete", url, params=params):
            pass
        self._set("cancelled", True)
        self._set("cancelled_reason", reason or None)

    async def get_attendance_xlsx(self) -> bytes:
        """Return Spond's own Excel report of the attendance.

        It is the same file as in the web client. See `examples/attendance.py`
        for how to make your own.

        ```python
        Path("attendance.xlsx").write_bytes(await event.get_attendance_xlsx())
        ```

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        client = self._connected_client
        url = client._url("sponds", self.uid, "export")
        async with client._request("get", url) as r:
            return await r.read()

    def _has_unclear_invitees(self) -> bool:
        """Return whether Spond sent an unexpected value where the invitees are."""
        only_messages = self.responses._unexpected == {"decline_messages"}
        if "responses" in self._unexpected and not only_messages:
            return True
        if "profiles" in self.recipients._unexpected:
            return True
        group = self.recipients.group
        return group is not None and "subgroups" in group._unexpected

    def _take_over(self, other: Self, keep: set[str]) -> None:
        super()._take_over(other, keep)
        self._recipients = None

    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        url = client._url("sponds", self.uid)
        async with client._request("post", url, json=changes) as r:
            return await r.json()


class MatchInfo(SpondModel):
    """Teams and score of a match.

    The score can only be changed in the Spond app.
    """

    type: str | None = None
    """`"HOME"` or `"AWAY"`."""
    team_name: str | None = None
    team_score: int | None = None
    team_colour: str | None = None
    opponent_name: str | None = None
    opponent_score: int | None = None
    opponent_colour: str | None = None
    scores_set: bool = False
    scores_final: bool = False
    scores_public: bool = False


class Match(Event):
    """An event that is a match."""

    match_info: MatchInfo = Field(default_factory=MatchInfo)

    async def get_lineups(self) -> list[Lineup]:
        """Return the line-ups for the match.

        A match can have several. They are made in the Spond app, and only the
        event's hosts and the group's administrators can see them.

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        client = self._connected_client
        url = client._url("sponds", self.uid, "lineups")
        async with client._request("get", url) as r:
            return [Lineup.from_api(lineup) for lineup in await r.json()]


def event_from_api(data: JSONDict, client: Spond) -> Event:
    """Return a `Match` if the event is one, or else an `Event`."""
    event_class = Match if data.get("matchEvent") else Event
    return event_class.from_api(data)._connect(client)
