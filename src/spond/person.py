"""Members of a group, and their guardians."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from . import JSONDict
from ._model import LenientDate, SpondModel, join_names


class PersonProfile(SpondModel):
    """The account a member or guardian uses to log in to Spond."""

    uid: str = Field(alias="id")
    first_name: str = ""
    last_name: str = ""
    email: str | None = None
    phone_number: str | None = None
    image_url: str | None = None
    contact_method: str | None = None
    unable_to_reach: bool = False


class Person(SpondModel):
    """What members and guardians have in common."""

    uid: str = Field(alias="id")
    first_name: str = ""
    last_name: str = ""
    email: str | None = None
    phone_number: str | None = None
    profile: PersonProfile | None = None
    """The person's account. None if they don't have one, for example children."""

    @property
    def full_name(self) -> str:
        """First and last name."""
        return join_names(self.first_name, self.last_name)

    def __str__(self) -> str:
        return f"{type(self).__name__}(uid={self.uid!r}, name={self.full_name!r})"


class Guardian(Person):
    """A guardian of a member. Can answer events for the member."""


class Member(Person):
    """A member of a group."""

    created_time: datetime | None = None
    date_of_birth: LenientDate = None
    gender: str | None = None
    nationality: str | None = None
    country: str | None = None
    address: list[str | None] = Field(default_factory=list)
    """The parts of the address. Parts that are not filled in are None."""
    image_url: str | None = None
    guardians: list[Guardian] = Field(default_factory=list)
    subgroup_uids: list[str] = Field(default_factory=list, alias="subGroups")
    role_uids: list[str] = Field(default_factory=list, alias="roles")
    respondent: bool = False
    """Whether the member can answer events. If not, they can't be invited."""
    custom_fields: JSONDict = Field(default_factory=dict, alias="fields")
    """Values of the group's custom fields. The keys are the `uid`s in
    `Group.field_defs`."""
