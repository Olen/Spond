"""Tests for the typed models."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest

from spond.chat import Chat
from spond.club import Transaction
from spond.comment import Comment
from spond.event import Event, Match, Responses
from spond.group import Group
from spond.lineup import Lineup
from spond.person import Member
from spond.post import Post
from spond.profile import Profile

if TYPE_CHECKING:
    from spond import JSONDict

EVENT: JSONDict = {
    "id": "E1",
    "heading": "Training",
    "startTimestamp": "2027-01-20T18:00:00Z",
    "location": {"id": "L1", "address": "Street 1"},
    "responses": {"acceptedIds": ["M1"], "waitinglistIds": ["M2"]},
    "somethingNew": {"a": 1},
}


def test_event__attributes() -> None:
    event = Event.model_validate(EVENT)

    assert event.uid == "E1"
    assert event.start_time == datetime(2027, 1, 20, 18, 0, tzinfo=UTC)
    assert event.end_time is None
    assert event.location is not None
    assert event.location.address == "Street 1"
    assert event.responses.accepted_uids == ["M1"]
    assert event.responses.waiting_list_uids == ["M2"]
    assert event.responses.declined_uids == []
    assert event.url == "https://spond.com/client/sponds/E1/"


def test_event__can_be_turned_back_into_a_dictionary() -> None:
    """Also for fields the library doesn't know."""
    dumped = Event.model_validate(EVENT).model_dump(mode="json", exclude_unset=True)

    assert dumped == EVENT


def test_match() -> None:
    match = Match.model_validate(
        {
            "id": "E1",
            "matchEvent": True,
            "matchInfo": {"type": "AWAY", "opponentName": "Rivals", "teamScore": 3},
        }
    )

    assert match.match_info.opponent_name == "Rivals"
    assert match.match_info.team_score == 3
    assert match.match_info.opponent_score is None


def test_in__raises_instead_of_always_being_false() -> None:
    with pytest.raises(TypeError, match="Use attributes"):
        assert "location" in Event.model_validate(EVENT)


def test_event__group_uid() -> None:
    event = Event.model_validate({"id": "E1", "recipients": {"group": {"id": "GID1"}}})

    assert event.group_uid == "GID1"
    assert Event.model_validate({"id": "E1"}).group_uid is None


def test_chat__with_message() -> None:
    chat = Chat.model_validate(
        {
            "id": "CHAT1",
            "participants": ["PROFILE1"],
            "message": {
                "chatId": "CHAT1",
                "msgNum": 7,
                "user": "PROFILE1",
                "text": "Hi",
            },
        }
    )

    assert chat.participant_uids == ["PROFILE1"]
    assert chat.message is not None
    assert chat.message.number == 7
    assert chat.message.user_uid == "PROFILE1"
    assert chat.message.text == "Hi"


def test_equal_when_the_contents_are_equal() -> None:
    event = Event.model_validate(EVENT)
    renamed = Event.model_validate({**EVENT, "heading": "Match"})

    assert event == Event.model_validate(EVENT)
    assert event != renamed
    assert event.uid == renamed.uid


def test_group__nested_objects() -> None:
    group = Group.model_validate(
        {
            "id": "GID1",
            "name": "Team",
            "subGroups": [{"id": "SUB1", "name": "Juniors"}],
            "roles": [{"id": "ROLE1", "name": "Coach", "permissions": ["events"]}],
            "fieldDefs": [{"id": "F1", "name": "Shirt size"}],
            "members": [
                {
                    "id": "M1",
                    "firstName": "Kari",
                    "lastName": "Nordmann",
                    "dateOfBirth": "2015-05-17",
                    "subGroups": ["SUB1"],
                    "roles": ["ROLE1"],
                    "fields": {"F1": "XL"},
                    "guardians": [
                        {"id": "G1", "firstName": "Ola", "profile": {"id": "P1"}}
                    ],
                }
            ],
        }
    )

    member = group.members[0]
    guardian = member.guardians[0]
    assert member.full_name == "Kari Nordmann"
    assert member.date_of_birth == date(2015, 5, 17)
    assert member.subgroup_uids == [group.subgroups[0].uid]
    assert member.role_uids == [group.roles[0].uid]
    assert member.custom_fields[group.field_defs[0].uid] == "XL"
    assert member.profile is None
    assert guardian.full_name == "Ola"
    assert guardian.profile is not None
    assert guardian.profile.uid == "P1"


@pytest.mark.parametrize("value", ["2012-03-99", "", None])
def test_member__invalid_date_of_birth(value: str | None) -> None:
    member = Member.from_api({"id": "M1", "dateOfBirth": value})

    assert member.date_of_birth is None


def test_member__address_with_missing_parts() -> None:
    member = Member.model_validate({"id": "M1", "address": ["Street 1", None]})

    assert member.address == ["Street 1", None]


def test_error_does_not_show_the_contents() -> None:
    with pytest.raises(ValueError, match="email") as exc_info:
        Member.model_validate({"id": "M1", "email": ["kari@example.invalid"]})

    assert "kari" not in str(exc_info.value)


def test_comment__replies() -> None:
    comment = Comment.model_validate(
        {"id": "C1", "text": "Hi", "children": [{"id": "C2", "text": "Hello"}]}
    )

    assert comment.children[0].text == "Hello"


def test_lineup__empty_position() -> None:
    lineup = Lineup.model_validate(
        {"id": "L1", "players": [{"x": 0.5, "y": 0.9}], "substitutes": []}
    )

    assert lineup.players[0].member_uid is None
    assert lineup.players[0].name == ""
    assert lineup.players[0].y == 0.9


def test_transaction() -> None:
    transaction = Transaction.model_validate(
        {"id": "T1", "paidAt": "2026-12-01T10:00:00Z", "paidByName": "Kari Nordmann"}
    )

    assert transaction.paid_at == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert transaction.paid_by_name == "Kari Nordmann"


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (Group(id="GID1", name="Team"), "Group(uid='GID1', name='Team')"),
        (
            Member.model_validate({"id": "M1", "firstName": "Kari"}),
            "Member(uid='M1', name='Kari')",
        ),
        (
            Match(id="E1", heading="Cup"),
            "Match(uid='E1', heading='Cup', start_time=None)",
        ),
    ],
)
def test_str__is_short(item: Group | Member | Match, expected: str) -> None:
    assert str(item) == expected


def test_repr__does_not_show_personal_details() -> None:
    member = Member.model_validate(
        {"id": "M1", "firstName": "Kari", "email": "kari@example.invalid"}
    )

    assert repr([member]) == "[Member(uid='M1', name='Kari')]"


def test_repr__does_not_show_decline_messages() -> None:
    responses = Responses.model_validate(
        {"declinedIds": ["M1"], "declineMessages": {"M1": {"message": "Sick"}}}
    )

    assert "declined=1" in repr(responses)
    assert "Sick" not in repr(responses)


def test_time__ignores_less_than_a_millisecond() -> None:
    time = datetime(2027, 1, 20, 18, 0, 0, 500, tzinfo=UTC)
    dumped = Event(id="E1", startTimestamp=time).model_dump(mode="json")

    assert dumped["startTimestamp"] == "2027-01-20T18:00:00Z"


def test_time__uses_the_same_format_as_spond() -> None:
    dumped = Post.model_validate(
        {"id": "POST1", "timestamp": "2026-12-01T10:00:00.270Z"}
    ).model_dump(mode="json", exclude_unset=True)

    assert dumped == {"id": "POST1", "timestamp": "2026-12-01T10:00:00.270Z"}


@pytest.mark.parametrize("value", ["02.03.2016", "2016-02-30"])
def test_member__setting_an_invalid_date_raises(value: str) -> None:
    member = Member.from_api({"id": "M1", "dateOfBirth": "2016-03-02"})

    with pytest.raises(ValueError, match="date_of_birth|dateOfBirth"):
        member.date_of_birth = value  # type: ignore[assignment]

    assert member.date_of_birth == date(2016, 3, 2)


POLL_POST: JSONDict = {
    "id": "POST1",
    "type": "POLL",
    "poll": {
        "id": "POLL1",
        "question": "Which day?",
        "dueBy": "2027-01-20T12:00:00Z",
        "multipleChoice": True,
        "options": [
            {"id": "O1", "text": "Monday", "votes": ["M1", "M2"]},
            {"id": "O2", "text": "Thursday", "votes": []},
        ],
        "blankVotes": ["M3"],
    },
    "reactions": {"❤️": {"PROFILE1": 1797940800270}},
    "media": [{"url": "https://example.invalid/1.jpg", "width": 1, "type": "IMAGE"}],
    "attachments": [{"id": "A1", "title": "Map", "media": "https://example.invalid/a"}],
}


def test_poll() -> None:
    poll = Post.model_validate(POLL_POST).poll

    assert poll is not None
    assert poll.question == "Which day?"
    assert poll.due == datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
    assert poll.multiple_choice is True
    assert poll.options[0].text == "Monday"
    assert poll.options[0].vote_uids == ["M1", "M2"]
    assert poll.blank_vote_uids == ["M3"]


def test_post__reactions_and_files() -> None:
    post = Post.model_validate(POLL_POST)

    time = post.reactions["❤️"]["PROFILE1"]
    assert time == datetime(2026, 12, 22, 12, 0, 0, 270000, tzinfo=UTC)
    assert post.media[0].type == "IMAGE"
    assert post.attachments[0].title == "Map"
    assert post.attachments[0].url == "https://example.invalid/a"
    assert post.model_dump(mode="json", exclude_unset=True) == POLL_POST


def test_event__tasks_recipients_and_responses() -> None:
    task = {"id": "T1", "name": "Cake", "remaining": 1, "accepted": [{"id": "M1"}]}
    member = {"id": "M1", "firstName": "Kari", "respondent": True}
    data: JSONDict = {
        "id": "E1",
        "updated": 1797940800270,
        "tasks": {"openTasks": [task], "assignedTasks": []},
        "recipients": {"group": {"id": "GID1", "name": "Team", "members": [member]}},
        "responses": {
            "declineMessages": {"M2": {"message": "Sick", "profileId": "PROFILE2"}},
            "registeredAttendance": {"M1": "ATTENDED"},
        },
    }

    event = Event.model_validate(data)

    assert event.updated == datetime(2026, 12, 22, 12, 0, 0, 270000, tzinfo=UTC)
    assert event.tasks.open_tasks[0].name == "Cake"
    assert event.tasks.open_tasks[0].accepted[0].uid == "M1"
    assert event.recipients.group is not None
    assert event.recipients.group.members[0].full_name == "Kari"
    assert event.responses.decline_messages["M2"].message == "Sick"
    assert event.responses.registered_attendance["M1"] == "ATTENDED"
    assert event.model_dump(mode="json", exclude_unset=True) == data


def test_profile__preferences() -> None:
    profile = Profile.model_validate(
        {
            "id": "PROFILE1",
            "preferences": {"globalPushPreferences": {"postPushDisabled": True}},
        }
    )

    assert profile.preferences.push.post_push_disabled is True
    assert profile.preferences.push.invitation_push_disabled is False
