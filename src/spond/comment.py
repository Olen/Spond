"""Comments on posts and events."""

from __future__ import annotations

from pydantic import Field

from . import JSONDict
from ._model import SpondModel, Timestamp


class Comment(SpondModel):
    """A comment on a post or an event."""

    uid: str = Field(alias="id")
    from_profile_uid: str | None = Field(default=None, alias="fromProfileId")
    """The `uid` of the account that wrote the comment, as in `Person.profile`."""
    timestamp: Timestamp | None = None
    text: str = ""
    """Empty if the comment is only an image."""
    image: JSONDict | None = None
    edited: bool = False
    children: list[Comment] = Field(default_factory=list)
    """Replies to this comment."""
    reactions: JSONDict = Field(default_factory=dict)

    def __str__(self) -> str:
        return f"Comment(uid={self.uid!r})"
