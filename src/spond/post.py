"""Posts and polls on group walls."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from . import JSONDict
from ._model import SpondModel
from .comment import Comment


class Post(SpondModel):
    """A post on a group wall."""

    uid: str = Field(alias="id")
    type: str = "PLAIN"
    """`"PLAIN"`, or `"POLL"` for polls."""
    title: str = ""
    body: str = ""
    timestamp: datetime | None = None
    group_uid: str | None = Field(default=None, alias="groupId")
    subgroup_uids: list[str] = Field(default_factory=list, alias="subGroupIds")
    owner_uid: str | None = Field(default=None, alias="ownerId")
    """The `uid` of the account that wrote the post, as in `Person.profile`."""
    visibility: str | None = None
    unread: bool = False
    muted: bool = False
    comments_disabled: bool = False
    comments: list[Comment] = Field(default_factory=list)
    reactions: JSONDict = Field(default_factory=dict)
    media: list[Any] = Field(default_factory=list)
    attachments: list[Any] = Field(default_factory=list)
    poll: JSONDict | None = None
    """The question and answers, if this is a poll."""

    def __str__(self) -> str:
        return f"Post(uid={self.uid!r}, title={self.title!r})"
