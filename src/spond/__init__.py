"""Unofficial Python SDK for the Spond API.

The main entry point is `spond.spond.Spond` for general account/event/group/
messaging access, and `spond.club.SpondClub` for the Spond Club finance API.

Accounts without two-factor authentication log in with email and password.
Accounts with SMS two-factor authentication raise `TwoFactorRequired` from
`login()`; submit the code with `login_2fa()`. Too many logins lock the
account (`LoginAttemptsExceeded`).
"""

from collections.abc import Awaitable, Callable
from typing import Any, TypeAlias

# `X as X` marks these as part of the public API. `__all__` would do the same, but
# makes pdoc leave out the submodules.
from .exceptions import AuthenticationError as AuthenticationError
from .exceptions import ChangesNotSavedError as ChangesNotSavedError
from .exceptions import EventNotFoundError as EventNotFoundError
from .exceptions import GroupNotFoundError as GroupNotFoundError
from .exceptions import LoginAttemptsExceeded as LoginAttemptsExceeded
from .exceptions import PersonNotFoundError as PersonNotFoundError
from .exceptions import SpondAPIError as SpondAPIError
from .exceptions import SpondError as SpondError
from .exceptions import SpondNotFoundError as SpondNotFoundError
from .exceptions import TwoFactorRequired as TwoFactorRequired
from .exceptions import UnexpectedValueWarning as UnexpectedValueWarning

JSONDict: TypeAlias = dict[str, Any]
"""Simple alias for type hinting `dict`s that can be passed to/from JSON-handling functions."""

TwoFactorCodeProvider: TypeAlias = Callable[[TwoFactorRequired], str | Awaitable[str]]
"""Callable passed as `two_factor_code`. Receives the challenge and returns the SMS code.

May be a normal function or an async function.
"""
