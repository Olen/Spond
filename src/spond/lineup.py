"""Line-ups for matches, and the formations they are based on."""

from __future__ import annotations

from pydantic import Field

from ._model import SpondModel


class Substitute(SpondModel):
    """A substitute in a line-up."""

    member_uid: str | None = Field(default=None, alias="membershipId")
    """The `uid` of the member. None if nobody is chosen."""
    name: str = Field(default="", alias="playerName")
    """Empty if nobody is chosen."""


class LineupPlayer(Substitute):
    """A position on the pitch, with the player in it.

    `x` and `y` go from 0.0 to 1.0. `y` is 0.0 at the opponent's goal and 1.0 at
    the team's own goal.
    """

    x: float
    y: float


class Lineup(SpondModel):
    """A line-up for a match, from `Spond.get_lineups()`."""

    uid: str = Field(alias="id")
    event_uid: str | None = Field(default=None, alias="spondId")
    name: str = ""
    activity_type: str | None = None
    visibility: str | None = None
    formation_uid: str | None = Field(default=None, alias="formationId")
    """The `uid` of a `Formation`. None if the players are placed freely."""
    players: list[LineupPlayer] = Field(default_factory=list)
    substitutes: list[Substitute] = Field(default_factory=list)


class FormationPosition(SpondModel):
    """A position in a formation, with `x` and `y` as in `LineupPlayer`."""

    name: str = ""
    """A translation key, such as `"lineup_football_goalkeeper"`."""
    x: float
    y: float


class Formation(SpondModel):
    """A formation that line-ups can use, from `Spond.get_formations()`."""

    uid: str = Field(alias="id")
    name: str = ""
    """For example `"4-4-2"`."""
    activity_type: str | None = None
    team_size: int | None = None
    positions: list[FormationPosition] = Field(default_factory=list)
