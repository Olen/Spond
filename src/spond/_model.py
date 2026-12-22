"""Shared base class for the typed models."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict
from pydantic.alias_generators import to_camel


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


def _parse_date(value: Any) -> Any:  # noqa: ANN401
    """Return None for dates that don't exist, such as `2012-03-99`."""
    if not isinstance(value, str):
        return value
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


LenientDate = Annotated[date | None, BeforeValidator(_parse_date)]
"""A date that is None if Spond sends an invalid one."""


def join_names(first_name: str, last_name: str) -> str:
    """Return the full name, also when one of the names is missing."""
    return f"{first_name} {last_name}".strip()
