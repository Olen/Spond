"""Comments on posts and events."""

from __future__ import annotations

from pydantic import Field

from ._model import Reactions, SpondModel, Timestamp
from .media import Image


class Comment(SpondModel):
    """A comment on a post or an event."""

    uid: str = Field(alias="id")
    from_profile_uid: str | None = Field(default=None, alias="fromProfileId")
    """The `uid` of the account that wrote the comment, as in `Person.profile`."""
    timestamp: Timestamp | None = None
    text: str = ""
    """Empty if the comment is only an image."""
    image: Image | None = None
    edited: bool = False
    children: list[Comment] = Field(default_factory=list)
    """Replies to this comment."""
    reactions: Reactions = Field(default_factory=dict)

    def __str__(self) -> str:
        return f"Comment(uid={self.uid!r})"
