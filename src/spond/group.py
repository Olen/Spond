"""Groups, with their subgroups, roles and custom fields."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from ._model import SpondModel
from .person import Member, PersonProfile


class Subgroup(SpondModel):
    """A part of a group. Members have its `uid` in `Member.subgroup_uids`."""

    uid: str = Field(alias="id")
    name: str = ""
    color: str | None = None
    image_url: str | None = None


class Role(SpondModel):
    """A role in a group. Members have its `uid` in `Member.role_uids`."""

    uid: str = Field(alias="id")
    name: str = ""
    permissions: list[str] = Field(default_factory=list)


class FieldDef(SpondModel):
    """A custom field that a group has added for its members.

    The value for each member is in `Member.custom_fields`:

    ```python
    for field in group.field_defs:
        print(field.name, member.custom_fields.get(field.uid))
    ```
    """

    uid: str = Field(alias="id")
    name: str = ""
    type: str = ""
    visibility: str | None = None
    permission: str | None = None
    required: bool = False
    locked: bool = False


class Group(SpondModel):
    """A group that the logged in user belongs to."""

    uid: str = Field(alias="id")
    name: str = ""
    activity: str | None = None
    welcome_message: str | None = None
    image_url: str | None = None
    signup_url: str | None = None
    created_time: datetime | None = None
    members: list[Member] = Field(default_factory=list)
    subgroups: list[Subgroup] = Field(default_factory=list, alias="subGroups")
    roles: list[Role] = Field(default_factory=list)
    field_defs: list[FieldDef] = Field(default_factory=list)
    contact_person: PersonProfile | None = None
    club_uid: str | None = Field(default=None, alias="clubId")
    club_name: str | None = None
    age_group: str | None = None
    organization_type: str | None = None
    country_code: str | None = None
    public: bool = False
    event_visibility: str | None = None
    member_permissions: list[str] = Field(default_factory=list)
    guardian_permissions: list[str] = Field(default_factory=list)
    admins_can_add_members: bool = False
    share_contact_info: bool = False
    contact_info_hidden: bool = False
    chat_age_limit: int | None = None

    def __str__(self) -> str:
        return f"Group(uid={self.uid!r}, name={self.name!r})"
