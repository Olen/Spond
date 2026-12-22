"""Remove values that have another type than expected from Spond's data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pydantic import ValidationError

    from . import JSONDict

Path = tuple[int | str, ...]
"""Where a value is, for example `("members", 3, "address")`."""


def remove_unexpected_values(data: JSONDict, error: ValidationError) -> dict[Path, str]:
    """Remove the fields in `data` that `error` is about.

    Returns the path to each removed field, with a description of the problem.
    """
    removed = {}
    for problem in error.errors():
        path = _path_to_field(problem["loc"], is_missing=problem["type"] == "missing")
        if path and _remove(data, path):
            removed[path] = problem["msg"]
    return removed


def without_nested_paths(problems: dict[Path, str]) -> dict[Path, str]:
    """Leave out the paths to something inside another of the paths."""
    result = {}
    for path, problem in problems.items():
        parents = [path[:length] for length in range(1, len(path))]
        if not any(parent in problems for parent in parents):
            result[path] = problem
    return result


def _path_to_field(location: Path, is_missing: bool) -> Path:
    """Return the path to the field that has to be left empty."""
    if is_missing:
        # An object can't be used without this value, so leave out the object.
        # If it is an item in a list, the list is kept, and the error is raised.
        location = location[:-1]
        if location and isinstance(location[-1], int):
            return ()
        return location

    # A problem with an item in a list applies to the whole list.
    while location and isinstance(location[-1], int):
        location = location[:-1]
    return location


def _remove(data: Any, path: Path) -> bool:  # noqa: ANN401
    """Remove the field at `path`. Returns False if it is already gone."""
    *parents, name = path
    for part in parents:
        if isinstance(data, dict) and part not in data:
            return False
        data = data[part]
    if name not in data:
        return False
    del data[name]
    return True
