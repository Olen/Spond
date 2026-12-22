"""The logged in user's own account."""

from __future__ import annotations

from pydantic import Field

from . import JSONDict
from ._model import LenientDate, SpondModel, join_names


class Profile(SpondModel):
    """The account of the logged in user, from `Spond.get_profile()`."""

    uid: str = Field(alias="id")
    first_name: str = ""
    last_name: str = ""
    primary_email: str | None = None
    phone_number: str | None = None
    formatted_phone_number: str | None = None
    image_url: str | None = None
    date_of_birth: LenientDate = None
    gender: str | None = None
    locale: str | None = None
    country_code: str | None = None
    timezone: str | None = None
    contact_method: str | None = None
    unable_to_reach: bool = False
    preferences: JSONDict = Field(default_factory=dict)

    @property
    def full_name(self) -> str:
        """First and last name."""
        return join_names(self.first_name, self.last_name)

    def __str__(self) -> str:
        return f"Profile(uid={self.uid!r}, name={self.full_name!r})"
