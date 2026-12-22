"""Tests for changing posts and members, and for sending messages."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from spond import SpondAPIError
from spond.group import Group, group_from_api
from spond.post import Post

if TYPE_CHECKING:
    from spond import JSONDict
    from spond.person import Member
    from spond.spond import Spond

    from .conftest import FakeApi

CHAT_URL = "https://chat.example.invalid"

POST: JSONDict = {
    "id": "POST1",
    "type": "PLAIN",
    "groupId": "GID1",
    "title": "Hello",
    "body": "Welcome",
    "comments": [{"id": "C1", "text": "Hi"}],
}

MEMBER: JSONDict = {
    "id": "M1",
    "firstName": "Kari",
    "lastName": "Nordmann",
    "phoneNumber": "+4790000000",
    "dateOfBirth": "2012-03-99",
    "fields": {"F1": "XL", "F2": "Blue"},
    "roles": ["ROLE1"],
    "profile": {"id": "PROFILE1"},
    "guardians": [
        {"id": "G1", "firstName": "Ola", "profile": {"id": "PROFILE2"}},
        {"id": "G2", "firstName": "Per"},
    ],
}


@pytest.fixture
def post(client: Spond) -> Post:
    return Post.model_validate(POST)._connect(client)


@pytest.fixture
def group(client: Spond) -> Group:
    return group_from_api({"id": "GID1", "members": [MEMBER]}, client)


@pytest.fixture
def member(group: Group) -> Member:
    return group.members[0]


class TestPost:
    @pytest.mark.asyncio
    async def test_save(self, api: FakeApi, post: Post) -> None:
        api.reply("put", "posts/POST1", {**POST, "title": "New"})

        post.title = "New"
        await post.save()

        assert [r.json for r in api.requests] == [{"title": "New"}]
        assert post.title == "New"

    @pytest.mark.asyncio
    async def test_add_comment(self, api: FakeApi, post: Post) -> None:
        api.reply("post", "posts/POST1/comments", {"id": "C2", "text": "Hello"})

        comment = await post.add_comment("Hello")

        assert api.requests[0].json == {
            "text": "Hello",
            "notifications": {"mentions": []},
        }
        assert comment.uid == "C2"
        assert [c.uid for c in post.comments] == ["C1", "C2"]

    @pytest.mark.asyncio
    async def test_comments_are_kept_after_save(self, api: FakeApi, post: Post) -> None:
        api.reply("post", "posts/POST1/comments", {"id": "C2", "text": "Hello"})
        reply = {**POST, "title": "New"}
        del reply["comments"]
        api.reply("put", "posts/POST1", reply)

        await post.add_comment("Hello")
        await post.update(title="New")

        assert [c.uid for c in post.comments] == ["C1", "C2"]

    @pytest.mark.asyncio
    async def test_delete(self, api: FakeApi, post: Post) -> None:
        api.reply("delete", "posts/POST1", {})

        await post.delete()

        assert [(r.method, r.path) for r in api.requests] == [("delete", "posts/POST1")]

    @pytest.mark.asyncio
    async def test_refused_delete_raises(self, api: FakeApi, post: Post) -> None:
        api.reply("delete", "posts/POST1", {"message": "Not allowed"}, 403)

        with pytest.raises(SpondAPIError, match="403"):
            await post.delete()

    @pytest.mark.asyncio
    async def test_created_post_can_be_changed(
        self, api: FakeApi, client: Spond
    ) -> None:
        api.reply("post", "posts", POST)
        api.reply("put", "posts/POST1", {**POST, "title": "New"})

        post = await client.create_post("GID1", "Hello", "Welcome")
        await post.update(title="New")

        assert post.title == "New"


class TestMember:
    @pytest.mark.asyncio
    async def test_save_sends_id_and_changes(
        self, api: FakeApi, member: Member
    ) -> None:
        """The invalid date of birth must not be sent as an empty value."""
        phone = "+4791234567"
        api.reply("post", "group/GID1/member", {**MEMBER, "phoneNumber": phone})

        await member.update(phone_number=phone)

        assert api.requests[0].json == {"id": "M1", "phoneNumber": phone}

    @pytest.mark.asyncio
    async def test_save_custom_field(self, api: FakeApi, member: Member) -> None:
        fields = {"F1": "L", "F2": "Blue"}
        api.reply("post", "group/GID1/member", {**MEMBER, "fields": fields})

        member.custom_fields["F1"] = "L"
        await member.save()

        assert api.requests[0].json == {"id": "M1", "fields": fields}

    @pytest.mark.asyncio
    async def test_guardians_still_work_after_save(
        self, api: FakeApi, client: Spond, member: Member
    ) -> None:
        api.reply("post", "group/GID1/member", {**MEMBER, "firstName": "Kaja"})
        await member.update(first_name="Kaja")
        client._chat_auth, client._chat_url = "CHAT_AUTH", CHAT_URL
        api.reply("post", f"{CHAT_URL}/messages", {})

        await member.guardians[0].send_message("Hi")

        assert api.requests[-1].json["recipient"] == "PROFILE2"


class TestMessages:
    @pytest.mark.asyncio
    async def test_first_message_logs_in_to_the_chat(
        self, api: FakeApi, member: Member
    ) -> None:
        api.reply("post", "chat", {"url": CHAT_URL, "auth": "CHAT_AUTH"})
        api.reply("post", f"{CHAT_URL}/messages", {})

        await member.send_message("Hi")

        assert [r.path for r in api.requests] == ["chat", f"{CHAT_URL}/messages"]
        assert api.requests[-1].headers == {"auth": "CHAT_AUTH"}
        assert api.requests[-1].json == {
            "text": "Hi",
            "type": "TEXT",
            "recipient": "PROFILE1",
            "groupId": "GID1",
        }

    @pytest.mark.asyncio
    async def test_person_without_account_raises(
        self, api: FakeApi, member: Member
    ) -> None:
        with pytest.raises(ValueError, match="'G2' has no Spond account"):
            await member.guardians[1].send_message("Hi")

        assert api.requests == []

    @pytest.mark.asyncio
    async def test_send_in_chat(self, api: FakeApi, client: Spond) -> None:
        client._chat_auth, client._chat_url = "CHAT_AUTH", CHAT_URL
        api.reply("get", f"{CHAT_URL}/chats/", [{"id": "CHAT1"}])
        api.reply("post", f"{CHAT_URL}/messages", {})

        chat = (await client.get_messages())[0]
        await chat.send("Hi")

        assert api.requests[-1].json == {
            "chatId": "CHAT1",
            "text": "Hi",
            "type": "TEXT",
        }

    @pytest.mark.asyncio
    async def test_refused_message_raises(
        self, api: FakeApi, client: Spond, member: Member
    ) -> None:
        client._chat_auth, client._chat_url = "CHAT_AUTH", CHAT_URL
        api.reply("post", f"{CHAT_URL}/messages", {"message": "Not allowed"}, 403)

        with pytest.raises(SpondAPIError, match="403"):
            await member.send_message("Hi")


@pytest.mark.asyncio
async def test_get_members_xlsx(api: FakeApi, group: Group) -> None:
    api.reply("get", "group/GID1/exportMembers", b"XLSX")

    assert await group.get_members_xlsx() == b"XLSX"
