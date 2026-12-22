"""Tests for values from Spond that have another type than expected."""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING, Any

import pytest

from spond import SpondError, UnexpectedValueWarning
from spond.event import Event, event_from_api
from spond.group import Group, group_from_api

if TYPE_CHECKING:
    from spond import JSONDict
    from spond.spond import Spond

    from .conftest import FakeApi


@pytest.mark.asyncio
async def test_only_that_field_is_empty(api: FakeApi, client: Spond) -> None:
    kari = {"id": "M1", "firstName": "Kari", "email": ["kari@example.invalid"]}
    ola = {"id": "M2", "firstName": "Ola", "email": "ola@example.invalid"}
    api.reply("get", "groups/", [{"id": "GID1", "members": [kari, ola]}, {"id": "G2"}])

    with pytest.warns(UnexpectedValueWarning, match=r"Group\.members\.email"):
        groups = await client.get_groups()

    assert [group.uid for group in groups] == ["GID1", "G2"]
    assert groups[0].members[0].first_name == "Kari"
    assert groups[0].members[0].email is None
    assert groups[0].members[1].email == "ola@example.invalid"


def test_warning_does_not_show_the_contents() -> None:
    with pytest.warns(UnexpectedValueWarning) as caught:
        Event.from_api({"id": "E1", "description": ["Secret"]})

    assert "Event.description" in str(caught[0].message)
    assert "Secret" not in str(caught[0].message)


def test_one_warning_for_the_same_field(client: Spond) -> None:
    members = [{"id": "M1", "email": 1}, {"id": "M2", "email": 2}]

    with pytest.warns(UnexpectedValueWarning) as caught:
        group_from_api({"id": "GID1", "members": members}, client)

    assert len(caught) == 1


def test_wrong_item_in_a_list_empties_the_list() -> None:
    with pytest.warns(UnexpectedValueWarning, match=r"Event\.behalfOfIds"):
        event = Event.from_api({"id": "E1", "behalfOfIds": ["M1", 2]})

    assert event.behalf_of_uids == []


def test_missing_id_raises() -> None:
    with pytest.raises(ValueError, match="id"):
        Event.from_api({"heading": "Training"})


def test_object_without_id_is_left_out() -> None:
    data = {"id": "GID1", "contactPerson": {"id": 5, "firstName": "Kari"}}

    with pytest.warns(UnexpectedValueWarning, match=r"Group\.contactPerson"):
        group = Group.from_api(data)

    assert group.contact_person is None


@pytest.mark.parametrize(
    "members",
    [
        [{"firstName": "Kari"}],
        [{"id": 5}],
        ["odd"],
        [{"firstName": "Kari"}, "odd"],
        [{"id": "M1", "guardians": [{"firstName": "Ola"}]}],
    ],
)
def test_unreadable_member_raises(members: list[Any]) -> None:
    """Leaving out the member, or all of them, could go unnoticed."""
    with pytest.raises(ValueError, match="members"):
        Group.from_api({"id": "GID1", "members": members})


def test_several_problems_in_the_same_object() -> None:
    data = {"id": "GID1", "contactPerson": {"id": 5, "email": 1}}

    with pytest.warns(UnexpectedValueWarning) as caught:
        group = Group.from_api(data)

    assert group.contact_person is None
    assert len(caught) == 1


def test_reply_that_is_not_an_object_raises() -> None:
    with pytest.raises(ValueError, match="valid dictionary"):
        Event.from_api(["E1"])  # type: ignore[arg-type]


def test_the_data_is_not_changed() -> None:
    data: JSONDict = {"id": "E1", "description": 1}

    with pytest.warns(UnexpectedValueWarning):
        Event.from_api(data)

    assert data == {"id": "E1", "description": 1}


def test_no_warning_for_expected_values() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Event.from_api({"id": "E1", "description": "Bring water"})


class TestSave:
    @staticmethod
    def _event(client: Spond, **fields: Any) -> Event:  # noqa: ANN401
        with pytest.warns(UnexpectedValueWarning):
            return event_from_api({"id": "E1", **fields}, client)

    @pytest.mark.asyncio
    async def test_other_fields_can_be_saved(self, api: FakeApi, client: Spond) -> None:
        event = self._event(client, description=1)
        api.reply("post", "sponds/E1", {"id": "E1", "heading": "New", "description": 1})

        with pytest.warns(UnexpectedValueWarning):
            await event.update(heading="New")

        assert api.requests[0].json == {"heading": "New"}

    @pytest.mark.asyncio
    async def test_that_field_can_not_be_saved(
        self, api: FakeApi, client: Spond
    ) -> None:
        event = self._event(client, description=1)

        with pytest.raises(SpondError, match="description"):
            await event.update(description="New")

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_field_with_an_unexpected_part_can_not_be_saved(
        self, api: FakeApi, client: Spond
    ) -> None:
        """Spond replaces the whole location, so the postal code would be lost."""
        event = self._event(client, location={"address": "Street", "postalCode": 150})
        assert event.location is not None

        event.location.address = "New street"
        with pytest.raises(SpondError, match="location"):
            await event.save()

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_still_refused_after_another_save(
        self, api: FakeApi, client: Spond
    ) -> None:
        event = self._event(client, description=1)
        api.reply("post", "sponds/E1", {"id": "E1", "heading": "New", "description": 1})
        with pytest.warns(UnexpectedValueWarning):
            await event.update(heading="New")

        with pytest.raises(SpondError, match="description"):
            await event.update(description="New")


@pytest.mark.asyncio
async def test_invite__raises_when_current_invitees_are_unknown(
    api: FakeApi, client: Spond
) -> None:
    """Spond gets the full list, so those who are missing could be removed."""
    event = event_from_api({"id": "E1"}, client)
    group = {"id": "GID1", "members": [{"id": "M1"}, {"id": "M2"}]}
    current = {
        "id": "E1",
        "recipients": {"group": group},
        "responses": {"acceptedIds": [1]},
    }
    api.reply("get", "sponds/E1", current)

    with (
        pytest.warns(UnexpectedValueWarning),
        pytest.raises(SpondError, match="invited"),
    ):
        await event.invite(["M2"])

    assert [r.method for r in api.requests] == ["get"]


@pytest.mark.asyncio
async def test_invite__works_when_only_the_decline_messages_are_unexpected(
    api: FakeApi, client: Spond
) -> None:
    group = {"id": "GID1", "members": [{"id": "M1"}, {"id": "M2"}]}
    responses = {"declinedIds": ["M1"], "declineMessages": "odd"}
    current = {"id": "E1", "recipients": {"group": group}, "responses": responses}
    api.reply("get", "sponds/E1", current)
    api.reply("post", "sponds/E1/recipients", {"id": "E1"})
    event = event_from_api({"id": "E1"}, client)

    with pytest.warns(UnexpectedValueWarning, match="declineMessages"):
        await event.invite(["M2"])

    assert api.requests[-1].json["groupMembers"] == ["M1", "M2"]


@pytest.mark.asyncio
async def test_invite__raises_when_there_are_no_readable_responses(
    api: FakeApi, client: Spond
) -> None:
    group = {"id": "GID1", "members": [{"id": "M1"}, {"id": "M2"}]}
    current = {"id": "E1", "recipients": {"group": group}, "responses": "odd"}
    api.reply("get", "sponds/E1", current)
    event = event_from_api({"id": "E1"}, client)

    with (
        pytest.warns(UnexpectedValueWarning),
        pytest.raises(SpondError, match="invited"),
    ):
        await event.invite(["M2"])


@pytest.mark.asyncio
async def test_field_edited_during_a_save_can_still_not_be_saved(
    client: Spond, monkeypatch: pytest.MonkeyPatch
) -> None:
    location = {"address": "Street", "postalCode": 150}
    with pytest.warns(UnexpectedValueWarning):
        event = event_from_api({"id": "E1", "location": location}, client)

    async def edit_during_save(client: Spond, changes: JSONDict) -> JSONDict:
        assert event.location is not None
        event.location.address = "New street"
        readable = {"address": "Street", "postalCode": "0150"}
        return {"id": "E1", "heading": "New", "location": readable}

    monkeypatch.setattr(Event, "_send_changes", staticmethod(edit_during_save))
    await event.update(heading="New")

    with pytest.raises(SpondError, match="'location' can't be saved"):
        await event.save()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "recipients",
    [
        {"group": {"id": "GID1", "members": "odd"}},
        {"group": {"id": "GID1", "members": [{"id": "M1"}], "subGroups": "odd"}},
        {"group": {"id": "GID1", "members": [{"id": "M1"}]}, "profiles": "odd"},
        {"group": "odd"},
        "odd",
    ],
)
async def test_invite__raises_when_recipients_are_unclear(
    recipients: JSONDict, api: FakeApi, client: Spond
) -> None:
    api.reply("get", "sponds/E1", {"id": "E1", "recipients": recipients})
    event = event_from_api({"id": "E1"}, client)

    with (
        pytest.warns(UnexpectedValueWarning),
        pytest.raises(SpondError, match="invited"),
    ):
        await event.invite(invite_all=True)

    assert [r.method for r in api.requests] == ["get"]


def test_warning_does_not_show_ids_or_emojis() -> None:
    data = {
        "id": "E1",
        "responses": {"declineMessages": {"ABCDEF": {"message": 1}}},
        "comments": [{"id": "C1", "reactions": {"❤️": {"ABCDEF": "odd"}}}],
    }

    with pytest.warns(UnexpectedValueWarning) as caught:
        event = Event.from_api(data)

    messages = " ".join(str(w.message) for w in caught)
    assert "Event.responses.declineMessages.message" in messages
    assert "Event.comments.reactions" in messages
    assert "ABCDEF" not in messages
    assert event.responses.decline_messages["ABCDEF"].message == ""


@pytest.mark.asyncio
async def test_invite__raises_when_messages_and_profiles_are_unexpected(
    api: FakeApi, client: Spond
) -> None:
    group = {"id": "GID1", "members": [{"id": "M1"}]}
    current = {
        "id": "E1",
        "recipients": {"group": group, "profiles": "odd"},
        "responses": {"declineMessages": "odd"},
    }
    api.reply("get", "sponds/E1", current)
    event = event_from_api({"id": "E1"}, client)

    with (
        pytest.warns(UnexpectedValueWarning),
        pytest.raises(SpondError, match="invited"),
    ):
        await event.invite(["M1"])

    assert [r.method for r in api.requests] == ["get"]


def test_group_without_id() -> None:
    event = Event.from_api({"id": "E1", "recipients": {"group": {}}})

    assert event.group_uid is None
