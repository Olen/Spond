"""Shared base class for the typed models."""

from __future__ import annotations

import copy
import warnings
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Annotated, Any, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    PlainSerializer,
    PrivateAttr,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)
from pydantic.alias_generators import to_camel

from . import UnexpectedValueWarning
from ._unexpected import Path, remove_unexpected_values, without_nested_paths

if TYPE_CHECKING:
    from . import JSONDict

_FROM_API = {"from_api": True}


class SpondModel(BaseModel):
    """Base class for everything returned by the `get_*` methods.

    - Attributes have Python names, such as `event.start_time`.
    - Fields that this library doesn't know are kept, under the name Spond uses.
    - Two objects are equal when their contents are equal. Compare `uid` to see
      whether they are the same thing in Spond.
    - `model_dump(mode="json")` returns a dictionary with the names Spond uses.
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="allow",
        validate_assignment=True,
        hide_input_in_errors=True,  # Keeps personal details out of logs.
    )

    _unexpected: set[str] = PrivateAttr(default_factory=set)
    """Names of the fields that are empty, or have an empty part, because Spond
    sent a value of another type than expected."""

    @classmethod
    def from_api(cls, data: JSONDict) -> Self:
        """Create an object from what Spond has sent.

        Fields with an unexpected type are left empty, with a warning. Only a
        missing `id`, or another value that is always needed, raises an error.
        """
        try:
            return cls.model_validate(data, context=_FROM_API)
        except ValidationError:
            if not isinstance(data, dict):
                raise

        problems = {}
        data = copy.deepcopy(data)
        while True:
            try:
                instance = cls.model_validate(data, context=_FROM_API)
                break
            except ValidationError as error:
                removed = remove_unexpected_values(data, error)
                if not removed:
                    raise
                problems.update(removed)

        problems = without_nested_paths(problems)
        messages = set()
        for path, problem in problems.items():
            instance._mark_as_unexpected(path)
            names = [part for part in path if _is_field_name(part)]
            messages.add(f"{'.'.join([cls.__name__, *map(str, names)])}: {problem}")
        for message in sorted(messages):
            warnings.warn(
                f"Spond sent an unexpected value, which is left empty. {message}",
                UnexpectedValueWarning,
                stacklevel=2,
            )
        return instance

    def _mark_as_unexpected(self, path: Path) -> None:
        """Remember the field at `path`, here and on the objects on the way to it."""
        name = self._python_name(str(path[0]))
        self._unexpected.add(name)
        value = getattr(self, name)
        for index, part in enumerate(path[1:], start=1):
            if isinstance(value, SpondModel):
                value._mark_as_unexpected(path[index:])
                return
            if index < len(path) - 1:
                value = value[part]

    @classmethod
    def _python_name(cls, api_name: str) -> str:
        """Return the name of the field that Spond calls `api_name`."""
        for name, field in cls.model_fields.items():
            if field.alias == api_name:
                return name
        return api_name

    def __repr__(self) -> str:
        # The default has all the contents, which may be personal details.
        return str(self)

    def __contains__(self, name: object) -> bool:
        # Without this, `"location" in event` would always be False.
        raise TypeError("Use attributes, such as `event.location is not None`.")

    def __eq__(self, other: object) -> bool:
        # Pydantic would also compare private attributes, such as the client.
        if not isinstance(other, SpondModel):
            return NotImplemented
        return (
            type(self) is type(other)
            and self.__dict__ == other.__dict__
            and self.__pydantic_extra__ == other.__pydantic_extra__
        )


def _is_field_name(part: int | str) -> bool:
    """Return False for positions in lists, and for keys such as ids and emojis."""
    return isinstance(part, str) and part.isascii() and part.isalpha()


def _validate_date(
    value: Any,  # noqa: ANN401
    validate: ValidatorFunctionWrapHandler,
    info: ValidationInfo,
) -> date | None:
    """Accept invalid dates from Spond, such as `2012-03-99`, but not from users."""
    try:
        return validate(value)
    except ValidationError:
        if info.context == _FROM_API:
            return None
        raise


LenientDate = Annotated[date | None, WrapValidator(_validate_date)]
"""A date that is None if Spond sends an invalid one."""


def _format_time(value: datetime) -> str:
    """Return the time as Spond writes it, for example `2026-12-01T10:00:00Z`."""
    utc = value.astimezone(UTC)
    precision = "milliseconds" if utc.microsecond >= 1000 else "seconds"
    return utc.isoformat(timespec=precision).replace("+00:00", "Z")


Timestamp = Annotated[AwareDatetime, PlainSerializer(_format_time, when_used="json")]
"""A time with a time zone."""


def _to_milliseconds(value: datetime) -> int:
    return round(value.timestamp() * 1000)


MillisecondTimestamp = Annotated[
    AwareDatetime, PlainSerializer(_to_milliseconds, when_used="json")
]
"""A time that Spond writes as the number of milliseconds since 1970."""

Reactions = dict[str, dict[str, MillisecondTimestamp]]
"""When people reacted. Look up an emoji to get the `uid`s of their accounts, with
the times: `{"❤️": {"<uid>": datetime}}`."""


def join_names(first_name: str, last_name: str) -> str:
    """Return the full name, also when one of the names is missing."""
    return f"{first_name} {last_name}".strip()
