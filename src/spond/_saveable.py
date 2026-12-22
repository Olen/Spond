"""Base classes for models that can send requests."""

from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, Self

from pydantic import PrivateAttr

from . import ChangesNotSavedError, JSONDict
from ._model import SpondModel

if TYPE_CHECKING:
    from .spond import Spond


class ConnectedModel(SpondModel):
    """A model that knows which client it was fetched with."""

    _client: Spond | None = PrivateAttr(default=None)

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
    """Fields that `save()` neither sends nor takes over from Spond's reply."""

    _saved: JSONDict = PrivateAttr(default_factory=dict)

    def _connect(self, client: Spond) -> Self:
        """Attach the client, and remember the current contents as saved."""
        self._client = client
        self._saved = self._contents()
        return self

    async def save(self) -> None:
        """Save the changes you have made to this object.

        Only the fields you have changed are sent, so changes made by others to
        other fields are kept. Afterwards, the object has the updated contents
        from Spond. Nothing is sent if nothing has changed.

        Raises
        ------
        SpondAPIError
            Spond refused the changes. They are still on this object, so you can
            correct them and try again.
        ChangesNotSavedError
            Spond accepted the request, but ignored some of the changes.
        """
        client = self._connected_client
        contents = self._contents()
        changed = [
            name for name, value in contents.items() if value != self._saved.get(name)
        ]
        if not changed:
            return

        reply = await self._send_changes(client, self._to_api(changed))
        ignored = self._replace_contents(reply, changed)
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
        for name, value in fields.items():
            setattr(self, name, value)
        await self.save()

    @abstractmethod
    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        """Send the changes to Spond, and return the reply."""

    def _contents(self) -> JSONDict:
        """Return the fields that `save()` looks at, by their Python names."""
        return self.model_dump(
            mode="json", by_alias=False, exclude=set(self._KEPT_ON_SAVE)
        )

    def _to_api(self, names: list[str]) -> JSONDict:
        """Return the given fields with the names and format Spond uses."""
        everything = self.model_dump(mode="json")
        only_set = self.model_dump(mode="json", exclude_unset=True)
        result = {}
        for name in names:
            field = type(self).model_fields.get(name)
            api_name = field.alias if field and field.alias else name
            result[api_name] = only_set.get(api_name, everything[api_name])
        return result

    def _replace_contents(self, reply: JSONDict, changed: list[str]) -> list[str]:
        """Take over the contents of Spond's reply after a save.

        Returns the names of changes that Spond ignored. They keep their new
        value on this object.
        """
        refreshed = type(self).model_validate(reply)
        saved = refreshed._contents()
        ignored = [n for n in changed if saved.get(n) == self._saved.get(n)]

        kept = {*self._KEPT_ON_SAVE, *ignored}
        for name in type(self).model_fields:
            if name not in kept:
                self._set(name, getattr(refreshed, name))
        extra = {n: v for n, v in (self.__pydantic_extra__ or {}).items() if n in kept}
        self.__pydantic_extra__ = {**(refreshed.__pydantic_extra__ or {}), **extra}
        self._saved = saved
        return ignored

    def _set(self, name: str, value: Any) -> None:  # noqa: ANN401
        """Set a field with a value from Spond, also if it is read-only."""
        self.__dict__[name] = value
        self.__pydantic_fields_set__.add(name)
