"""The logged in user's own account."""

from __future__ import annotations

from pydantic import Field

from ._model import LenientDate, SpondModel, join_names


class PushPreferences(SpondModel):
    """Which notifications the user has turned off."""

    accept_push_disabled: bool = False
    decline_push_disabled: bool = False
    accept_task_push_disabled: bool = False
    decline_task_push_disabled: bool = False
    invitation_push_disabled: bool = False
    post_push_disabled: bool = False
    reminder_push_disabled: bool = False
    comment_notifications: str = ""


class Preferences(SpondModel):
    """The user's own settings."""

    push: PushPreferences = Field(
        default_factory=PushPreferences, alias="globalPushPreferences"
    )
    targeted_ads_disabled: bool = False
    partner_promo_disabled: bool = False
    cashback_promo_disabled: bool = False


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
    preferences: Preferences = Field(default_factory=Preferences)

    @property
    def full_name(self) -> str:
        """First and last name."""
        return join_names(self.first_name, self.last_name)

    def __str__(self) -> str:
        return f"Profile(uid={self.uid!r}, name={self.full_name!r})"
