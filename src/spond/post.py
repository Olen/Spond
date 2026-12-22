"""Posts and polls on group walls."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import Field

from . import JSONDict
from ._saveable import SaveableModel
from .comment import Comment

if TYPE_CHECKING:
    from .spond import Spond


class Post(SaveableModel):
    """A post or poll on a group wall.

    Change the fields you want, and call `save()`:

    ```python
    post.title = "New title"
    await post.save()
    ```
    """

    _KEPT_ON_SAVE: ClassVar[frozenset[str]] = frozenset({"comments"})

    uid: str = Field(alias="id", frozen=True)
    type: str = Field(default="PLAIN", frozen=True)
    """`"PLAIN"`, or `"POLL"` for polls."""
    title: str = ""
    body: str = ""
    """Spond doesn't allow an empty text."""
    timestamp: datetime | None = Field(default=None, frozen=True)
    group_uid: str | None = Field(default=None, alias="groupId", frozen=True)
    subgroup_uids: list[str] = Field(default_factory=list, alias="subGroupIds")
    owner_uid: str | None = Field(default=None, alias="ownerId", frozen=True)
    """The `uid` of the account that wrote the post, as in `Person.profile`."""
    visibility: str | None = Field(default=None, frozen=True)
    unread: bool = Field(default=False, frozen=True)
    muted: bool = Field(default=False, frozen=True)
    comments_disabled: bool = False
    comments: list[Comment] = Field(default_factory=list, frozen=True)
    """Add one with `add_comment()`."""
    reactions: JSONDict = Field(default_factory=dict, frozen=True)
    media: list[Any] = Field(default_factory=list)
    attachments: list[Any] = Field(default_factory=list)
    poll: JSONDict | None = Field(default=None, frozen=True)
    """The question and answers, if this is a poll."""

    def __str__(self) -> str:
        return f"Post(uid={self.uid!r}, title={self.title!r})"

    async def add_comment(self, text: str) -> Comment:
        """Write a comment on the post. It is also added to `comments`.

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        client = self._connected_client
        url = client._url("posts", self.uid, "comments")
        data = {"text": text, "notifications": {"mentions": []}}
        async with client._request("post", url, json=data) as r:
            comment = Comment.model_validate(await r.json())
        self.comments.append(comment)
        return comment

    async def delete(self) -> None:
        """Delete the post. This can't be undone.

        Raises
        ------
        SpondAPIError
            The request failed.
        """
        client = self._connected_client
        url = client._url("posts", self.uid)
        async with client._request("delete", url):
            pass

    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        url = client._url("posts", self.uid)
        async with client._request("put", url, json=changes) as r:
            return await r.json()


def post_from_api(data: JSONDict, client: Spond) -> Post:
    """Return a `Post` that can be changed."""
    return Post.model_validate(data)._connect(client)
