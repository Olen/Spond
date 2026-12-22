"""Posts and polls on group walls."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pydantic import Field

from . import JSONDict
from ._model import Reactions, SpondModel, Timestamp
from ._saveable import SaveableModel
from .comment import Comment
from .media import Attachment, Media

if TYPE_CHECKING:
    from .spond import Spond


class PollOption(SpondModel):
    """One of the answers in a poll."""

    uid: str = Field(alias="id")
    text: str = ""
    vote_uids: list[str] = Field(default_factory=list, alias="votes")
    """The `uid`s of the members who have voted for it."""


class Poll(SpondModel):
    """The question and answers of a poll."""

    uid: str = Field(alias="id")
    type: str = ""
    """`"TEXT"`, or `"TIME"` if the answers are times."""
    question: str = ""
    description: str = ""
    options: list[PollOption] = Field(default_factory=list)
    due: Timestamp | None = Field(default=None, alias="dueBy")
    """Deadline for voting."""
    expired: bool = False
    multiple_choice: bool = False
    hide_votes: bool = False
    blank_vote_uids: list[str] = Field(default_factory=list, alias="blankVotes")
    """The `uid`s of the members who have voted blank."""
    behalf_of_uids: list[str] = Field(default_factory=list, alias="behalfOfIds")
    """Members that the logged in user can vote for."""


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
    timestamp: Timestamp | None = Field(default=None, frozen=True)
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
    reactions: Reactions = Field(default_factory=dict, frozen=True)
    media: list[Media] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    poll: Poll | None = Field(default=None, frozen=True)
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
            comment = Comment.from_api(await r.json())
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
    return Post.from_api(data)._connect(client)
