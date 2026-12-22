"""Events and matches."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from . import JSONDict
from ._model import SpondModel
from .comment import Comment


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


class Responses(SpondModel):
    """Who is invited to an event, by what they have answered.

    The lists have the `uid`s of members.
    """

    accepted_uids: list[str] = Field(default_factory=list, alias="acceptedIds")
    declined_uids: list[str] = Field(default_factory=list, alias="declinedIds")
    unanswered_uids: list[str] = Field(default_factory=list, alias="unansweredIds")
    waiting_list_uids: list[str] = Field(default_factory=list, alias="waitinglistIds")
    unconfirmed_uids: list[str] = Field(default_factory=list, alias="unconfirmedIds")
    decline_messages: JSONDict = Field(default_factory=dict)
    """Reasons for declining. The keys are the `uid`s of members."""


class Event(SpondModel):
    """An event. Matches are a `Match`, which is also an `Event`."""

    uid: str = Field(alias="id")
    heading: str = ""
    description: str = ""
    type: str = ""
    """For example `"EVENT"`, `"RECURRING"` or `"AVAILABILITY"`."""
    start_time: datetime | None = Field(default=None, alias="startTimestamp")
    end_time: datetime | None = Field(default=None, alias="endTimestamp")
    open_ended: bool = False
    """The event has no end time. Spond may still set `end_time`."""
    meetup_time: datetime | None = Field(default=None, alias="meetupTimestamp")
    """When to meet, if it is before the start."""
    meetup_prior: int | None = None
    """Minutes from meeting to start."""
    location: Location | None = None

    responses: Responses = Field(default_factory=Responses)
    recipients: JSONDict = Field(default_factory=dict)
    """The group the event belongs to. See `responses` for who is invited."""
    owners: list[Owner] = Field(default_factory=list)
    creator_uid: str | None = Field(default=None, alias="creatorId")
    behalf_of_uids: list[str] = Field(default_factory=list, alias="behalfOfIds")
    """Members that the logged in user can answer for."""
    max_accepted: int = 0
    """How many can accept before the rest go on the waiting list. 0 is no limit."""
    rsvp_date: datetime | None = None
    """Deadline for answering."""
    invite_time: datetime | None = None
    """When the invitations are sent, if that is later."""
    auto_accept: bool = False
    auto_reminder_type: str = "DISABLED"

    comments: list[Comment] = Field(default_factory=list)
    comments_disabled: bool = False
    attachments: list[Any] = Field(default_factory=list)
    tasks: JSONDict = Field(default_factory=dict)

    cancelled: bool = False
    cancelled_reason: str | None = None
    expired: bool = False
    hidden: bool = False
    muted: bool = False
    registered: bool = False
    visibility: str | None = None
    participants_hidden: bool = False

    match_event: bool = False
    series_uid: str | None = Field(default=None, alias="seriesId")
    series_ordinal: int | None = None
    modified_from_series: bool = False
    created_time: datetime | None = None
    updated: int | None = None

    @property
    def url(self) -> str:
        """Address of the event in the web client."""
        return f"https://spond.com/client/sponds/{self.uid}/"

    def __str__(self) -> str:
        return (
            f"{type(self).__name__}(uid={self.uid!r}, heading={self.heading!r}, "
            f"start_time={self.start_time})"
        )


class MatchInfo(SpondModel):
    """Teams and score of a match."""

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


def event_from_api(data: JSONDict) -> Event:
    """Return a `Match` if the event is one, or else an `Event`."""
    if data.get("matchEvent"):
        return Match.model_validate(data)
    return Event.model_validate(data)
