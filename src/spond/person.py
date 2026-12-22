"""Members of a group, and their guardians."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pydantic import Field, PrivateAttr

from . import JSONDict
from ._model import LenientDate, SpondModel, Timestamp, join_names
from ._saveable import ConnectedModel, SaveableModel

if TYPE_CHECKING:
    from .spond import Spond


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

    def __str__(self) -> str:
        return f"PersonProfile(uid={self.uid!r})"


class Person(ConnectedModel):
    """What members and guardians have in common."""

    _group_uid: str = PrivateAttr(default="")

    uid: str = Field(alias="id", frozen=True)
    first_name: str = ""
    last_name: str = ""
    email: str | None = None
    phone_number: str | None = None
    profile: PersonProfile | None = Field(default=None, frozen=True)
    """The person's account. None if they don't have one, for example children."""

    @property
    def full_name(self) -> str:
        """First and last name."""
        return join_names(self.first_name, self.last_name)

    def __str__(self) -> str:
        return f"{type(self).__name__}(uid={self.uid!r}, name={self.full_name!r})"

    async def send_message(self, text: str) -> None:
        """Send a message to this person, in a chat with only the two of you.

        Raises
        ------
        ValueError
            The person has no Spond account.
        SpondAPIError
            The request failed.
        """
        if self.profile is None:
            raise ValueError(f"The person with uid {self.uid!r} has no Spond account.")
        await self._connected_client._send_chat_message(
            {
                "text": text,
                "type": "TEXT",
                "recipient": self.profile.uid,
                "groupId": self._group_uid,
            }
        )


class Guardian(Person):
    """A guardian of a member. Can answer events for the member.

    Guardians can't be changed with this library.
    """


class RecipientMember(Person):
    """A member of the group an event belongs to, as listed in the event.

    It has fewer details than a `Member`, and can't be changed.
    """

    respondent: bool = False
    """Whether the member can answer events. If not, they can't be invited."""
    guardians: list[Guardian] = Field(default_factory=list)

    def _connect_to_group(self, client: Spond, group_uid: str) -> None:
        self._connect(client)
        self._group_uid = group_uid
        for guardian in self.guardians:
            guardian._connect(client)
            guardian._group_uid = group_uid


class Member(Person, SaveableModel):
    """A member of a group.

    Change the fields you want, and call `save()`:

    ```python
    member = await s.get_person("Kari Nordmann")
    member.phone_number = "+4791234567"
    await member.save()
    ```
    """

    _KEPT_ON_SAVE: ClassVar[frozenset[str]] = frozenset({"guardians"})

    created_time: Timestamp | None = Field(default=None, frozen=True)
    date_of_birth: LenientDate = None
    gender: str | None = None
    nationality: str | None = None
    country: str | None = None
    address: list[str | None] = Field(default_factory=list)
    """The four parts of the address. Parts that are not filled in are None. Set all
    of them to `""` to remove the address."""
    image_url: str | None = None
    guardians: list[Guardian] = Field(default_factory=list, frozen=True)
    subgroup_uids: list[str] = Field(default_factory=list, alias="subGroups")
    role_uids: list[str] = Field(default_factory=list, alias="roles")
    respondent: bool = False
    """Whether the member can answer events. If not, they can't be invited."""
    custom_fields: JSONDict = Field(default_factory=dict, alias="fields")
    """Values of the group's custom fields. The keys are the `uid`s in
    `Group.field_defs`."""

    def _connect_to_group(self, client: Spond, group_uid: str) -> None:
        self._connect(client)
        self._group_uid = group_uid
        for guardian in self.guardians:
            guardian._connect(client)
            guardian._group_uid = group_uid

    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        url = client._url("group", self._group_uid, "member")
        async with client._request("post", url, json={"id": self.uid, **changes}) as r:
            reply = await r.json()
        # Keep the guardians on this object, which are connected to the client.
        reply.pop("guardians", None)
        return reply
