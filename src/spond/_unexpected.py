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
    Nothing is removed if an object in a list can't be read, such as a member
    without an id. Leaving it out, or the whole list, could go unnoticed.
    """
    paths = {}
    for problem in error.errors():
        location = problem["loc"]
        if problem["type"] == "missing":
            # The object that lacks the value can't be used.
            location = location[:-1]
            is_object = True
        else:
            is_object = problem["type"] == "model_type"

        if not location or (is_object and isinstance(location[-1], int)):
            return {}
        paths[_path_to_field(location)] = problem["msg"]

    return {path: message for path, message in paths.items() if _remove(data, path)}


def without_nested_paths(problems: dict[Path, str]) -> dict[Path, str]:
    """Leave out the paths to something inside another of the paths."""
    result = {}
    for path, problem in problems.items():
        parents = [path[:length] for length in range(1, len(path))]
        if not any(parent in problems for parent in parents):
            result[path] = problem
    return result


def _path_to_field(location: Path) -> Path:
    """Return the path to the field, also if the problem is an item in its list."""
    while isinstance(location[-1], int):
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
