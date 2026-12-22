"""Chats and their messages."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from . import JSONDict
from ._model import SpondModel, Timestamp
from ._saveable import ConnectedModel


class Message(SpondModel):
    """A message in a chat. Messages have no `uid`, only a number in the chat."""

    chat_uid: str | None = Field(default=None, alias="chatId")
    number: int | None = Field(default=None, alias="msgNum")
    type: str = ""
    """For example `"TEXT"`, `"IMAGES"` or `"SPOND"` for a shared event."""
    user_uid: str | None = Field(default=None, alias="user")
    """The `uid` of the sender's account, as in `Person.profile`. None for
    messages from Spond itself."""
    timestamp: Timestamp | None = None
    text: str = ""
    """Empty for messages that are not text."""
    images: list[Any] = Field(default_factory=list)
    reactions: JSONDict = Field(default_factory=dict)

    def __str__(self) -> str:
        return f"Message(chat_uid={self.chat_uid!r}, number={self.number!r})"


class Chat(ConnectedModel):
    """A chat with one or more people."""

    uid: str = Field(alias="id")
    name: str = ""
    """Empty for some chats, for example with one person."""
    type: str = ""
    group_uid: str | None = Field(default=None, alias="groupId")
    participant_uids: list[str] = Field(default_factory=list, alias="participants")
    """The `uid`s of the participants' accounts, as in `Person.profile`."""
    newest_timestamp: Timestamp | None = None
    unread: bool = False
    muted: bool = False
    message: Message | None = None
    """The latest message."""

    def __str__(self) -> str:
        return f"Chat(uid={self.uid!r}, name={self.name!r})"

    async def send(self, text: str) -> None:
        """Send a message in this chat.

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        await self._connected_client._send_chat_message(
            {"chatId": self.uid, "text": text, "type": "TEXT"}
        )
