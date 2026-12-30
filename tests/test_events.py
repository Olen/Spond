"""Tests for changing events."""

from __future__ import annotations

import asyncio
import copy
import pickle
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import pytest

from spond import ChangesNotSavedError, SpondAPIError
from spond.event import Event, Location, Match, event_from_api
from spond.media import Attachment

from .conftest import FakeResponse

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from spond import JSONDict
    from spond.spond import Spond

    from .conftest import FakeApi

EVENT: JSONDict = {
    "id": "E1",
    "heading": "Training",
    "description": "Bring water",
    "startTimestamp": "2027-01-20T18:00:00Z",
    "rsvpDate": "2027-01-19T18:00:00Z",
    "maxAccepted": 5,
    "location": {"id": "L1", "feature": "Arena", "address": "Street 1"},
    "comments": [{"id": "C1", "text": "Hi"}],
    "recipients": {
        "group": {
            "id": "GID1",
            "members": [{"id": "M1"}, {"id": "M2"}, {"id": "M3"}, {"id": "M4"}],
            "subGroups": [{"id": "SUB1", "name": "Juniors"}],
        },
        "profiles": [{"id": "PROFILE9"}],
    },
    "responses": {"acceptedIds": ["M1"], "unansweredIds": ["M2", "PROFILE9"]},
}


def reply_to_save(**changes: Any) -> JSONDict:  # noqa: ANN401
    """Return Spond's reply to a save, which has no recipients or comments."""
    reply = {**EVENT, **changes}
    del reply["recipients"], reply["comments"]
    return {key: value for key, value in reply.items() if value is not None}


@pytest.fixture
def event(client: Spond) -> Event:
    return event_from_api(EVENT, client)


@pytest.fixture
def match(client: Spond) -> Match:
    info = {"teamName": "Us", "opponentName": "Them", "scoresSet": False}
    match = event_from_api({**EVENT, "matchEvent": True, "matchInfo": info}, client)
    assert isinstance(match, Match)
    return match


class SlowSpondEvent:
    """The event at Spond. Other calls can run while it answers."""

    def __init__(self) -> None:
        self.contents = copy.deepcopy(EVENT)

    @asynccontextmanager
    async def request(
        self,
        method: str,
        url: str,
        json: JSONDict | None = None,
        params: JSONDict | None = None,
    ) -> AsyncIterator[FakeResponse]:
        if json is not None and url.endswith("/recipients"):
            self.contents["responses"] = {"unansweredIds": json["groupMembers"]}
        elif json is not None:
            self.contents.update(json)
        answer = copy.deepcopy(self.contents)
        await asyncio.sleep(0)
        yield FakeResponse(answer, 200)


@pytest.fixture
def spond_event(client: Spond, monkeypatch: pytest.MonkeyPatch) -> SlowSpondEvent:
    slow_event = SlowSpondEvent()
    monkeypatch.setattr(client, "_request", slow_event.request)
    return slow_event


class TestSave:
    @pytest.mark.asyncio
    async def test_sends_all_changes_in_one_request(
        self, api: FakeApi, event: Event
    ) -> None:
        new = {"heading": "Match", "startTimestamp": "2027-01-20T19:00:00Z"}
        api.reply("post", "sponds/E1", reply_to_save(**new, updated=1797940800000))

        event.heading = "Match"
        event.start_time = datetime(2027, 1, 20, 19, 0, tzinfo=UTC)
        await event.save()

        assert [r.json for r in api.requests] == [new]
        assert event.updated == datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

    @pytest.mark.asyncio
    async def test_keeps_what_the_reply_leaves_out(
        self, api: FakeApi, event: Event
    ) -> None:
        api.reply("post", "sponds/E1", reply_to_save(heading="Match"))

        await event.update(heading="Match")

        assert event.comments[0].text == "Hi"
        assert event.group_uid == "GID1"

    @pytest.mark.asyncio
    async def test_takes_over_changes_made_by_others(
        self, api: FakeApi, event: Event
    ) -> None:
        reply = reply_to_save(heading="Match", description="Changed by others")
        api.reply("post", "sponds/E1", reply)

        await event.update(heading="Match")

        assert api.requests[0].json == {"heading": "Match"}
        assert event.description == "Changed by others"

    @pytest.mark.asyncio
    async def test_does_not_add_empty_fields_to_the_dictionary(
        self, api: FakeApi, event: Event
    ) -> None:
        reply = reply_to_save(heading="Match")
        api.reply("post", "sponds/E1", reply)

        await event.update(heading="Match")

        dumped = event.model_dump(mode="json", exclude_unset=True)
        assert dumped == {**EVENT, "heading": "Match"}

    @pytest.mark.asyncio
    async def test_sends_nothing_without_changes(
        self, api: FakeApi, event: Event
    ) -> None:
        event.heading = "Training"
        await event.save()

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_sends_nothing_the_second_time(
        self, api: FakeApi, event: Event
    ) -> None:
        api.reply("post", "sponds/E1", reply_to_save(heading="Match"))

        await event.update(heading="Match")
        await event.save()

        assert len(api.requests) == 1

    @pytest.mark.asyncio
    async def test_finds_changes_inside_a_field(
        self, api: FakeApi, event: Event
    ) -> None:
        location = {"id": "L1", "feature": "Arena", "address": "Street 2"}
        api.reply("post", "sponds/E1", reply_to_save(location=location))

        assert event.location is not None
        event.location.address = "Street 2"
        await event.save()

        assert api.requests[0].json == {"location": location}

    @pytest.mark.asyncio
    async def test_finds_changes_in_a_list_that_was_missing(
        self, api: FakeApi, event: Event
    ) -> None:
        file = {"id": "FILE1", "title": "Map"}
        api.reply("post", "sponds/E1", reply_to_save(attachments=[file]))

        event.attachments.append(Attachment(id="FILE1", title="Map"))
        await event.save()

        assert api.requests[0].json == {"attachments": [file]}

    @pytest.mark.asyncio
    async def test_new_location(self, api: FakeApi, event: Event) -> None:
        location = {"address": "Street 2"}
        api.reply("post", "sponds/E1", reply_to_save(location=location))

        await event.update(location=Location(address="Street 2"))

        assert api.requests[0].json == {"location": location}

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("name", "api_name", "value"),
        [
            ("description", "description", ""),
            ("rsvp_date", "rsvpDate", None),
            ("location", "location", None),
            ("max_accepted", "maxAccepted", 0),
        ],
    )
    async def test_can_clear_a_field(
        self,
        name: str,
        api_name: str,
        value: str | int | None,
        api: FakeApi,
        event: Event,
    ) -> None:
        reply = reply_to_save()
        del reply[api_name]
        api.reply("post", "sponds/E1", reply)

        await event.update(**{name: value})

        assert api.requests[0].json == {api_name: value}
        assert getattr(event, name) == value

    @pytest.mark.asyncio
    async def test_refused_changes_can_be_saved_later(
        self, api: FakeApi, event: Event
    ) -> None:
        event.heading = "Match"
        api.reply("post", "sponds/E1", {"message": "Not allowed"}, status=403)
        with pytest.raises(SpondAPIError, match="403.*Not allowed"):
            await event.save()
        assert event.heading == "Match"

        api.reply("post", "sponds/E1", reply_to_save(heading="Match"))
        await event.save()

        assert api.requests[1].json == {"heading": "Match"}

    @pytest.mark.asyncio
    async def test_ignored_changes_raise(self, api: FakeApi, event: Event) -> None:
        api.reply("post", "sponds/E1", reply_to_save(heading="Match"))

        with pytest.raises(ChangesNotSavedError, match="auto_accept") as exc_info:
            await event.update(heading="Match", auto_accept=True)

        assert exc_info.value.fields == ["auto_accept"]
        assert event.auto_accept is True
        await self._assert_only_unsaved_field_is_sent_again(api, event)

    @staticmethod
    async def _assert_only_unsaved_field_is_sent_again(
        api: FakeApi, event: Event
    ) -> None:
        with pytest.raises(ChangesNotSavedError):
            await event.save()
        assert api.requests[1].json == {"autoAccept": True}

    @pytest.mark.asyncio
    async def test_misspelled_field_raises(self, api: FakeApi, event: Event) -> None:
        api.reply("post", "sponds/E1", reply_to_save())
        event.headign = "Match"  # type: ignore[attr-defined]

        with pytest.raises(ChangesNotSavedError, match="headign"):
            await event.save()

    @pytest.mark.asyncio
    async def test_update_with_unknown_field_raises(
        self, api: FakeApi, event: Event
    ) -> None:
        with pytest.raises(ValueError, match="headign"):
            await event.update(heading="Match", headign="Match")

        assert event.heading == "Training"
        assert api.requests == []

    @pytest.mark.parametrize(
        ("name", "value"),
        [("uid", "E2"), ("responses", {}), ("cancelled", True), ("comments", [])],
    )
    def test_read_only_field_raises(
        self,
        name: str,
        value: Any,  # noqa: ANN401
        event: Event,
    ) -> None:
        with pytest.raises(ValueError, match="frozen"):
            setattr(event, name, value)

    def test_time_without_time_zone_raises(self, event: Event) -> None:
        with pytest.raises(ValueError, match="timezone"):
            event.start_time = datetime(2027, 1, 20, 18, 0)

    @pytest.mark.asyncio
    async def test_match_stays_a_match(self, api: FakeApi, match: Match) -> None:
        info = {"teamName": "Us", "opponentName": "Rivals", "scoresSet": False}
        reply = reply_to_save(matchEvent=True, matchInfo=info)
        api.reply("post", "sponds/E1", reply)

        match.match_info.opponent_name = "Rivals"
        await match.save()

        assert api.requests[0].json == {"matchInfo": info}
        assert match.match_info.opponent_name == "Rivals"

    @pytest.mark.asyncio
    async def test_ignored_change_inside_a_field_raises(
        self, api: FakeApi, match: Match
    ) -> None:
        """Spond saves the name of the opponent, but not the score."""
        info = {"teamName": "Us", "opponentName": "Rivals", "scoresSet": False}
        reply = reply_to_save(matchEvent=True, matchInfo=info)
        api.reply("post", "sponds/E1", reply)

        match.match_info.opponent_name = "Rivals"
        match.match_info.team_score = 3
        with pytest.raises(ChangesNotSavedError, match="match_info"):
            await match.save()

        assert match.match_info.team_score == 3

    @pytest.mark.asyncio
    async def test_new_location_may_keep_the_old_id(
        self, api: FakeApi, event: Event
    ) -> None:
        location = {"id": "L1", "address": "Street 2"}
        api.reply("post", "sponds/E1", reply_to_save(location=location))

        await event.update(location=Location(address="Street 2"))

        assert event.location is not None
        assert event.location.uid == "L1"

    @pytest.mark.asyncio
    async def test_changes_made_during_a_save_are_kept(
        self, api: FakeApi, event: Event, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def edit_during_save(client: Spond, changes: JSONDict) -> JSONDict:
            event.description = "Written during the save"
            return reply_to_save(heading="Match")

        with monkeypatch.context() as patch:
            patch.setattr(Event, "_send_changes", staticmethod(edit_during_save))
            await event.update(heading="Match")
        assert event.heading == "Match"
        assert event.description == "Written during the save"

        new = "Written during the save"
        api.reply("post", "sponds/E1", reply_to_save(heading="Match", description=new))
        await event.save()
        assert api.requests[0].json == {"description": new}

    @pytest.mark.asyncio
    async def test_overlapping_saves_of_the_same_change(
        self, event: Event, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def slow_reply(client: Spond, changes: JSONDict) -> JSONDict:
            await asyncio.sleep(0)
            return reply_to_save(heading="Match")

        monkeypatch.setattr(Event, "_send_changes", staticmethod(slow_reply))
        event.heading = "Match"

        await asyncio.gather(event.save(), event.save())

        assert event.heading == "Match"

    @pytest.mark.asyncio
    async def test_overlapping_save_can_set_the_old_value_back(
        self, spond_event: SlowSpondEvent, event: Event
    ) -> None:
        event.heading = "Match"
        first = asyncio.create_task(event.save())
        await asyncio.sleep(0)
        event.heading = "Training"
        await event.save()
        await first

        assert spond_event.contents["heading"] == "Training"
        assert event.heading == "Training"

    @pytest.mark.asyncio
    async def test_responses_changed_during_a_save_are_kept(
        self, api: FakeApi, event: Event, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        api.reply("put", "sponds/E1/responses/M2", {"acceptedIds": ["M1", "M2"]})

        async def answer_during_save(client: Spond, changes: JSONDict) -> JSONDict:
            await event.change_response("M2", accepted=True)
            return reply_to_save(heading="Match")

        monkeypatch.setattr(Event, "_send_changes", staticmethod(answer_during_save))
        await event.update(heading="Match")

        assert event.responses.accepted_uids == ["M1", "M2"]

    @pytest.mark.asyncio
    async def test_ignored_part_of_a_new_field_raises(
        self, api: FakeApi, client: Spond
    ) -> None:
        event = event_from_api({"id": "E1"}, client)
        api.reply("post", "sponds/E1", {"id": "E1", "location": {"address": "Street"}})

        with pytest.raises(ChangesNotSavedError, match="location"):
            await event.update(location=Location(feature="Arena", address="Street"))

        assert event.location is not None
        assert event.location.feature == "Arena"

    @pytest.mark.asyncio
    async def test_update_with_an_iterator(self, api: FakeApi, event: Event) -> None:
        file = {"id": "FILE1", "title": "Map"}
        api.reply("post", "sponds/E1", reply_to_save(attachments=[file]))

        await event.update(attachments=iter([file]))

        assert api.requests[0].json == {"attachments": [file]}

    @pytest.mark.asyncio
    async def test_takes_over_new_responses(self, api: FakeApi, event: Event) -> None:
        reply = reply_to_save(heading="Match", responses={"acceptedIds": ["M1", "M2"]})
        api.reply("post", "sponds/E1", reply)

        await event.update(heading="Match")

        assert event.responses.accepted_uids == ["M1", "M2"]

    @pytest.mark.asyncio
    async def test_same_time_in_another_time_zone_is_no_change(
        self, api: FakeApi, event: Event
    ) -> None:
        assert event.start_time is not None
        event.start_time = event.start_time.astimezone(timezone(timedelta(hours=1)))

        await event.save()

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_update_with_one_invalid_value_changes_nothing(
        self, api: FakeApi, event: Event
    ) -> None:
        with pytest.raises(ValueError, match="start_time|startTimestamp"):
            await event.update(heading="Match", start_time="tomorrow")

        assert event.heading == "Training"
        assert api.requests == []

    @pytest.mark.asyncio
    async def test_without_client_raises(self) -> None:
        event = Event.model_validate(EVENT)

        with pytest.raises(RuntimeError, match="was not fetched"):
            await event.update(heading="Match")


@pytest.mark.asyncio
async def test_deep_copy_shares_the_client(api: FakeApi, event: Event) -> None:
    api.reply("post", "sponds/E1", reply_to_save(heading="Copy"))

    duplicate = copy.deepcopy(event)
    await duplicate.update(heading="Copy")

    assert event.heading == "Training"
    assert duplicate.heading == "Copy"


@pytest.mark.asyncio
async def test_copies_made_during_a_save_can_be_saved(
    spond_event: SlowSpondEvent, event: Event
) -> None:
    event.heading = "Match"
    first = asyncio.create_task(event.save())
    second = asyncio.create_task(event.save())
    await asyncio.sleep(0)

    deep_copy = copy.deepcopy(event)
    unpickled = pickle.loads(pickle.dumps(event))
    unpickled._connect(event._connected_client)
    await asyncio.wait_for(deep_copy.update(description="Copy"), timeout=1)
    await asyncio.wait_for(unpickled.update(description="Pickled"), timeout=1)
    await asyncio.gather(first, second)

    assert deep_copy.description == "Copy"
    assert unpickled.description == "Pickled"


@pytest.mark.asyncio
@pytest.mark.parametrize("make_copy", [copy.copy, copy.deepcopy, Event.model_copy])
async def test_copy_does_not_wait_for_the_original(
    make_copy: Callable[[Event], Event], spond_event: SlowSpondEvent, event: Event
) -> None:
    async with event._lock:
        duplicate = make_copy(event)
        await asyncio.wait_for(duplicate.update(heading="Copy"), timeout=1)

    assert duplicate.heading == "Copy"
    assert event.heading == "Training"


def test_pickle_leaves_out_the_client(event: Event) -> None:
    pickled = pickle.dumps(event)

    assert b"PASSWORD" not in pickled
    assert b"TOKEN" not in pickled
    assert pickle.loads(pickled) == event


def test_events_from_different_clients_can_be_equal(event: Event) -> None:
    assert event == Event.model_validate(EVENT)


@pytest.mark.asyncio
async def test_refresh(api: FakeApi, event: Event) -> None:
    api.reply("get", "sponds/E1", {**EVENT, "description": "New"})
    event.heading = "Not saved"

    await event.refresh()
    await event.save()

    assert event.heading == "Training"
    assert event.description == "New"
    assert [r.method for r in api.requests] == ["get"]


class TestInvite:
    @pytest.fixture(autouse=True)
    def replies(self, api: FakeApi) -> None:
        api.reply("get", "sponds/E1", EVENT)
        invited = {"acceptedIds": ["M1"], "unansweredIds": ["M2", "M3"]}
        reply = reply_to_save(responses=invited)
        api.reply("post", "sponds/E1/recipients", reply)

    @pytest.mark.asyncio
    async def test_keeps_current_invitees(self, api: FakeApi, event: Event) -> None:
        event.heading = "Not saved yet"

        await event.invite(["M2", "M3"])

        assert api.requests[-1].json == {
            "profiles": [{"id": "PROFILE9"}],
            "group": {"id": "GID1", "subGroups": [{"id": "SUB1"}]},
            "groupMembers": ["M1", "M2", "M3"],
        }
        assert event.responses.unanswered_uids == ["M2", "M3"]
        assert event.heading == "Not saved yet"

    @pytest.mark.asyncio
    async def test_overlapping_invitations_are_all_sent(
        self, spond_event: SlowSpondEvent, event: Event
    ) -> None:
        await asyncio.gather(event.invite(["M3"]), event.invite(["M4"]))

        assert event.responses.all_uids == ["M1", "M2", "M3", "M4"]
        assert spond_event.contents["responses"] == {
            "unansweredIds": ["M1", "M2", "M3", "M4"]
        }

    @pytest.mark.asyncio
    async def test_invite_all(self, api: FakeApi, event: Event) -> None:
        await event.invite(invite_all=True)

        assert api.requests[-1].json["groupMembers"] == ["M1", "M2", "M3", "M4"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("member_uids", "invite_all"), [(None, False), (["M3"], True)]
    )
    async def test_requires_exactly_one_choice(
        self,
        member_uids: list[str] | None,
        invite_all: bool,
        api: FakeApi,
        event: Event,
    ) -> None:
        with pytest.raises(ValueError, match="either"):
            await event.invite(member_uids, invite_all)

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_unknown_member_raises(self, api: FakeApi, event: Event) -> None:
        with pytest.raises(ValueError, match="UNKNOWN"):
            await event.invite(["M3", "UNKNOWN"])

        assert [r.method for r in api.requests] == ["get"]


class TestChangeResponse:
    @pytest.mark.asyncio
    async def test_accept(self, api: FakeApi, event: Event) -> None:
        api.reply("put", "sponds/E1/responses/M2", {"acceptedIds": ["M1", "M2"]})

        await event.change_response("M2", accepted=True)

        assert api.requests[0].json == {"accepted": "true"}
        assert event.responses.accepted_uids == ["M1", "M2"]

    @pytest.mark.asyncio
    async def test_decline_with_message(self, api: FakeApi, event: Event) -> None:
        api.reply("put", "sponds/E1/responses/M1", {"declinedIds": ["M1"]})

        await event.change_response("M1", accepted=False, decline_message="Sick")

        assert api.requests[0].json == {"accepted": "false", "declineMessage": "Sick"}

    @pytest.mark.asyncio
    async def test_message_when_accepting_raises(self, event: Event) -> None:
        with pytest.raises(ValueError, match="declining"):
            await event.change_response("M1", accepted=True, decline_message="Sick")

    @pytest.mark.asyncio
    async def test_not_invited_raises(self, api: FakeApi, event: Event) -> None:
        api.reply("put", "sponds/E1/responses/M9", {"message": "Not found"}, 404)

        with pytest.raises(SpondAPIError, match="404"):
            await event.change_response("M9", accepted=True)

        assert event.responses.accepted_uids == ["M1"]


class TestAddTask:
    @pytest.mark.asyncio
    async def test_sends_only_the_new_task(self, api: FakeApi, event: Event) -> None:
        cake = {"id": "T1", "name": "Cake", "type": "OPEN", "remaining": 2}
        coffee = {"id": "T2", "name": "Coffee", "type": "OPEN"}
        tasks = {"openTasks": [cake, coffee], "assignedTasks": []}
        api.reply("post", "sponds/E1", reply_to_save(tasks=tasks))
        event.heading = "Not saved yet"

        await event.add_task("Coffee", limit=2)

        task = {
            "type": "OPEN",
            "name": "Coffee",
            "description": "",
            "adultsOnly": False,
            "limit": 2,
        }
        assert api.requests[0].json == {
            "tasks": {"openTasks": [task], "assignedTasks": []}
        }
        assert [t.name for t in event.tasks.open_tasks] == ["Cake", "Coffee"]
        assert event.heading == "Not saved yet"

    @pytest.mark.asyncio
    async def test_refused_raises(self, api: FakeApi, event: Event) -> None:
        api.reply("post", "sponds/E1", {"message": "Not allowed"}, 403)

        with pytest.raises(SpondAPIError, match="403"):
            await event.add_task("Coffee")

        assert event.tasks.open_tasks == []


@pytest.mark.asyncio
async def test_message_to_someone_in_the_recipients(
    api: FakeApi, client: Spond
) -> None:
    client._chat_auth, client._chat_url = "CHAT_AUTH", "https://chat.example"
    api.reply("post", "https://chat.example/messages", {})
    member = {"id": "M1", "profile": {"id": "PROFILE1"}}
    group = {"id": "GID1", "members": [member]}
    event = event_from_api({"id": "E1", "recipients": {"group": group}}, client)

    assert event.recipients.group is not None
    await event.recipients.group.members[0].send_message("Hi")

    assert api.requests[0].json["recipient"] == "PROFILE1"
    assert api.requests[0].json["groupId"] == "GID1"


class TestCancel:
    @pytest.mark.asyncio
    async def test_notifies_nobody_by_default(self, api: FakeApi, event: Event) -> None:
        api.reply("delete", "sponds/E1", {})

        await event.cancel()

        assert api.requests[0].params == {"quiet": "true"}
        assert event.cancelled is True

    @pytest.mark.asyncio
    async def test_with_reason(self, api: FakeApi, event: Event) -> None:
        api.reply("delete", "sponds/E1", {})

        await event.cancel(notify=True, reason="Snow")

        assert api.requests[0].params == {"quiet": "false", "reason": "Snow"}
        assert event.cancelled_reason == "Snow"

    @pytest.mark.asyncio
    async def test_reason_without_notify_raises(
        self, api: FakeApi, event: Event
    ) -> None:
        with pytest.raises(ValueError, match="notify"):
            await event.cancel(reason="Snow")

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_refused_raises(self, api: FakeApi, event: Event) -> None:
        api.reply("delete", "sponds/E1", {"message": "Not allowed"}, 403)

        with pytest.raises(SpondAPIError, match="403"):
            await event.cancel()

        assert event.cancelled is False


@pytest.mark.asyncio
async def test_get_attendance_xlsx(api: FakeApi, event: Event) -> None:
    api.reply("get", "sponds/E1/export", b"XLSX")

    assert await event.get_attendance_xlsx() == b"XLSX"


@pytest.mark.asyncio
async def test_get_lineups(api: FakeApi, match: Match) -> None:
    player = {"playerName": "Player One", "membershipId": "M1", "x": 0.5, "y": 0.9}
    lineup = {"id": "L1", "spondId": "E1", "players": [player], "substitutes": []}
    api.reply("get", "sponds/E1/lineups", [lineup])

    lineups = await match.get_lineups()

    assert lineups[0].event_uid == "E1"
    assert lineups[0].players[0].member_uid == "M1"


@pytest.mark.asyncio
async def test_logs_in_when_there_is_no_token(
    api: FakeApi, client: Spond, event: Event
) -> None:
    client.token = None
    api.reply("post", "auth2/login", {"accessToken": {"token": "NEW"}})
    api.reply("post", "sponds/E1", reply_to_save(heading="Match"))

    await event.update(heading="Match")

    assert [r.path for r in api.requests] == ["auth2/login", "sponds/E1"]
