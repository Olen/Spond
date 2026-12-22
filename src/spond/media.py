"""Images, videos and other files."""

from __future__ import annotations

from pydantic import Field

from ._model import SpondModel, Timestamp


class Image(SpondModel):
    """An image."""

    url: str = ""
    width: int | None = None
    height: int | None = None


class Media(Image):
    """An image or a video in a post."""

    type: str = ""
    """`"IMAGE"` or `"VIDEO"`."""
    thumbnail_url: str | None = None


class Attachment(SpondModel):
    """A file attached to an event or a post."""

    uid: str = Field(alias="id")
    title: str = ""
    url: str = Field(default="", alias="media")
    media_type: str | None = None
    owner_uid: str | None = Field(default=None, alias="ownerId")
    """The `uid` of the account that added the file, as in `Person.profile`."""
    timestamp: Timestamp | None = None

    def __str__(self) -> str:
        return f"Attachment(uid={self.uid!r}, title={self.title!r})"
