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

    def _connect(self, client: Spond) -> Self:
        """Attach the client, and return the same object."""
        self._client = client
        return self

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
    """Fields that `save()` doesn't replace with the contents of Spond's reply."""

    _saved: JSONDict = PrivateAttr(default_factory=dict)

    def _connect(self, client: Spond) -> Self:
        """Attach the client, and remember the current contents as saved."""
        self._saved = self._contents()
        return super()._connect(client)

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
        changed = self._changed_fields()
        if not changed:
            return

        reply = await self._send_changes(client, self._to_api(changed))
        refreshed = type(self).model_validate(reply)
        saved = refreshed._contents()
        ignored = [name for name in changed if saved.get(name) == self._saved.get(name)]

        self._take_over(refreshed, keep={*self._KEPT_ON_SAVE, *ignored})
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
        for name, value in fields.items():
            setattr(self, name, value)
        await self.save()

    @abstractmethod
    async def _send_changes(self, client: Spond, changes: JSONDict) -> JSONDict:
        """Send the changes to Spond, and return the reply."""

    def _contents(self) -> JSONDict:
        """Return the contents that can be changed, by their Python names."""
        fields = type(self).model_fields
        read_only = {name for name, field in fields.items() if field.frozen}
        return self.model_dump(mode="json", by_alias=False, exclude=read_only)

    def _changed_fields(self) -> list[str]:
        """Return the names of the fields that differ from what Spond has."""
        return [
            name
            for name, value in self._contents().items()
            if value != self._saved.get(name)
        ]

    def _to_api(self, names: list[str]) -> JSONDict:
        """Return the given fields with the names and format Spond uses."""
        everything = self.model_dump(mode="json")
        # Leaves out empty defaults inside fields, such as `location.country`.
        without_defaults = self.model_dump(mode="json", exclude_unset=True)
        changes = {}
        for name in names:
            api_name = self._api_name(name)
            if api_name in without_defaults:
                changes[api_name] = without_defaults[api_name]
            else:
                # A list or dictionary that was missing, and is changed in place.
                changes[api_name] = everything[api_name]
        return changes

    @classmethod
    def _api_name(cls, name: str) -> str:
        """Return the name Spond uses. Unknown fields already have that name."""
        field = cls.model_fields.get(name)
        if field is None or field.alias is None:
            return name
        return field.alias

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

        kept_as_set = self.model_fields_set & keep
        self.__pydantic_fields_set__ = (other.model_fields_set - keep) | kept_as_set

    def _set(self, name: str, value: Any) -> None:  # noqa: ANN401
        """Set a field with a value from Spond, also if it is read-only."""
        self.__dict__[name] = value
        self.__pydantic_fields_set__.add(name)
