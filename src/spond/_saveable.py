"""Base classes for models that can send requests."""

from __future__ import annotations

import asyncio
from abc import abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, Self

from pydantic import PrivateAttr

from . import ChangesNotSavedError, JSONDict, SpondError
from ._model import SpondModel

if TYPE_CHECKING:
    from .spond import Spond


class ConnectedModel(SpondModel):
    """A model that knows which client it was fetched with."""

    _client: Spond | None = PrivateAttr(default=None)

    def _connect(self, client: Spond) -> Self:
        """Attach the client, and return the same object."""
        self._client = client
        return self

    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> Self:
        """Return a copy that uses the same client."""
        memo = memo if memo is not None else {}
        memo[id(self._client)] = self._client
        return super().__deepcopy__(memo)

    def __getstate__(self) -> dict[Any, Any]:
        """Leave out the client when pickling, since it has the password."""
        state = super().__getstate__()
        private = state["__pydantic_private__"]
        state["__pydantic_private__"] = {**private, "_client": None}
        return state

    @property
    def _connected_client(self) -> Spond:
        if self._client is None:
            raise RuntimeError(
                f"This {type(self).__name__} was not fetched with a `Spond` client."
            )
        return self._client


class SaveableModel(ConnectedModel):
    """A model with `save()` and `update()`.

    It remembers the contents it last got from Spond, so that `save()` can find
    out what has changed since then.
    """

    _KEPT_ON_SAVE: ClassVar[frozenset[str]] = frozenset()
    """Fields that keep their contents if Spond's reply to `save()` lacks them."""

    _saved: JSONDict = PrivateAttr(default_factory=dict)
    """The contents Spond has, by the names Spond uses."""

    _lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    """Held while changes are sent, so that overlapping calls wait for each other."""

    def _connect(self, client: Spond) -> Self:
        """Attach the client, and remember the current contents as saved."""
        self._saved = self._contents()
        return super()._connect(client)

    def __copy__(self) -> Self:
        """Return a copy with its own lock."""
        duplicate = super().__copy__()
        duplicate._lock = asyncio.Lock()
        return duplicate

    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> Self:
        """Return a copy with its own lock."""
        memo = memo if memo is not None else {}
        memo[id(self._lock)] = asyncio.Lock()
        return super().__deepcopy__(memo)

    def __getstate__(self) -> dict[Any, Any]:
        """Use a new lock when pickling, since one in use can't be pickled."""
        state = super().__getstate__()
        state["__pydantic_private__"]["_lock"] = asyncio.Lock()
        return state

    async def save(self) -> None:
        """Save the changes you have made to this object.

        Only the fields you have changed are sent, so changes made by others to
        other fields are kept. Afterwards, the object has the updated contents
        from Spond. Nothing is sent if nothing has changed. If another `save()` on
        this object is still running, this waits for it first.

        Raises
        ------
        SpondAPIError
            Spond refused the changes. They are still on this object, so you can
            correct them and try again.
        ChangesNotSavedError
            Spond accepted the request, but ignored some of the changes.
        SpondError
            A changed field had an unexpected value from Spond, see
            `UnexpectedValueWarning`. Saving it could delete that value.
        """
        async with self._lock:
            await self._save_changes()

    async def _save_changes(self) -> None:
        """Send the changes, and take over the updated contents."""
        client = self._connected_client
        changes = self._changes()
        if not changes:
            return

        saved_before = self._saved
        sent = self.model_dump(mode="json")
        reply = await self._send_changes(client, changes)
        refreshed = type(self).from_api(reply)
        saved = refreshed._contents()

        ignored = [
            self._python_name(name)
            for name, value in changes.items()
            if _is_ignored(value, saved_before.get(name), saved.get(name))
        ]
        changed_during_save = [
            self._python_name(name)
            for name, value in self.model_dump(mode="json").items()
            if value != sent.get(name)
        ]
        missing = self._KEPT_ON_SAVE - refreshed.model_fields_set

        self._take_over(refreshed, keep={*ignored, *changed_during_save, *missing})
        self._saved = saved
        if ignored:
            raise ChangesNotSavedError(ignored)

    async def update(self, **fields: Any) -> None:  # noqa: ANN401
        """Set one or more fields, and save them.

        ```python
        await event.update(heading="New heading", description="")
        ```

        This also saves changes you have made earlier. See `save()` for the
        errors it can raise.
        """
        unknown = sorted(set(fields) - set(type(self).model_fields))
        if unknown:
            raise ValueError(f"{type(self).__name__} has no fields called {unknown}")
        # Tried on a copy first, so that an invalid value leaves this object as it was.
        checked = self.model_copy()
        for name, value in fields.items():
            setattr(checked, name, value)
        for name in fields:
            setattr(self, name, getattr(checked, name))
        await self.save()

    @abstractmethod
    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        """Send the changes to Spond, and return the reply."""

    def _contents(self) -> JSONDict:
        """Return the contents that can be changed, by the names Spond uses."""
        fields = type(self).model_fields
        read_only = {name for name, field in fields.items() if field.frozen}
        return self.model_dump(mode="json", exclude=read_only)

    def _changes(self) -> JSONDict:
        """Return the contents that differ from what Spond has."""
        changed = []
        for name, value in self._contents().items():
            if value == self._saved.get(name):
                continue
            if self._python_name(name) in self._unexpected:
                raise SpondError(
                    f"{self._python_name(name)!r} can't be saved, since Spond has a "
                    f"value there that this library doesn't understand."
                )
            changed.append(name)
            # Not set yet if it is a missing list that is changed in place.
            self.__pydantic_fields_set__.add(self._python_name(name))

        # Leaves out empty defaults inside fields, such as `location.country`.
        without_defaults = self.model_dump(mode="json", exclude_unset=True)
        return {name: without_defaults[name] for name in changed}

    def _take_over(self, other: Self, keep: set[str]) -> None:
        """Replace the contents with those of `other`, except the fields in `keep`."""
        for name in type(self).model_fields:
            if name not in keep:
                self.__dict__[name] = other.__dict__[name]

        extra = dict(other.__pydantic_extra__ or {})
        for name, value in (self.__pydantic_extra__ or {}).items():
            if name in keep:
                extra[name] = value
        self.__pydantic_extra__ = extra
        self._unexpected = other._unexpected | (self._unexpected & keep)

        kept_as_set = self.model_fields_set & keep
        self.__pydantic_fields_set__ = (other.model_fields_set - keep) | kept_as_set

    def _set(self, name: str, value: Any) -> None:  # noqa: ANN401
        """Set a field with a value from Spond, also if it is read-only."""
        self.__dict__[name] = value
        self.__pydantic_fields_set__.add(name)


def _is_ignored(sent: Any, before: Any, after: Any) -> bool:  # noqa: ANN401
    """Return whether Spond kept the old value, or a part of it."""
    if after == before:
        return True
    if before is None:
        before = {}
    if not (
        isinstance(sent, dict) and isinstance(before, dict) and isinstance(after, dict)
    ):
        return False
    for name, value in sent.items():
        is_changed = value != before.get(name)
        if is_changed and _is_ignored(value, before.get(name), after.get(name)):
            return True
    return False
