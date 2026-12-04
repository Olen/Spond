"""Unofficial Python SDK for the Spond API.

The main entry point is `spond.spond.Spond` for general account/event/group/
messaging access, and `spond.club.SpondClub` for the Spond Club finance API.

Accounts without two-factor authentication log in with email and password.
Accounts with SMS two-factor authentication raise `TwoFactorRequired` from
`login()`; submit the code with `login_2fa()`. Repeated password logins are
not used to obtain a new code, because Spond sends a fresh SMS each time and
locks the account (`LoginAttemptsExceeded`) after too many attempts.
"""

from collections.abc import Awaitable, Callable
from typing import Any, TypeAlias

JSONDict: TypeAlias = dict[str, Any]
"""Simple alias for type hinting `dict`s that can be passed to/from JSON-handling functions."""


class AuthenticationError(Exception):
    """Raised when login to the Spond API fails.

    Typical causes:

    - Incorrect username or password.
    - The Spond login API has changed shape and the response no longer
      contains an `accessToken`.

    SMS two-factor authentication and the too-many-attempts lockout are
    reported as subclasses (`TwoFactorRequired` and `LoginAttemptsExceeded`)
    so callers can handle them separately. Both still match
    `except AuthenticationError`.

    The exception message includes any of the response's whitelisted
    diagnostic fields (`error`, `errorKey`, `errorCode`, `message`) so
    most error cases are self-explanatory. Other response fields — such
    as 2FA challenge tokens and (masked) `phoneNumber` — are intentionally
    dropped from the message to avoid leaking them into application logs.
    """


class TwoFactorRequired(AuthenticationError):
    """Password was accepted, and Spond sent an SMS code instead of a token.

    Raised by `login()` when the response carries a challenge (`token`,
    `phoneNumber`, and `channel` ``"sms"``) rather than an `accessToken`.
    The same challenge is stored on the client. Submit the code with
    `login_2fa()`; request another SMS with `resend_2fa()`.

    Calling `login()` again while this challenge is pending does **not**
    repeat the password request. Spond starts a new challenge and sends
    another SMS on every password login, and enough of those lock the
    account.

    The challenge token and phone number are available as attributes.
    They are omitted from the exception message so a log of the message
    does not record them.

    `as_dict()` returns the same fields as a JSON-serialisable dict. Pass
    that dict to `resume_challenge()` on a new client, or to the
    `challenge_token` / `challenge_phone` / `challenge_channel` constructor
    arguments, then `login_2fa(code)`. Neither path posts the password again.

    Attributes
    ----------
    token : str
        Challenge token from the login response. `login_2fa()` reads the
        token stored on the client, which matches this value unless
        `resend_2fa()` has since replaced it.
    phone_number : str
        Value of the API's `phoneNumber` field (often masked) for the
        handset that received the SMS.
    channel : str
        How the code was sent. The web client uses ``"sms"``.
    """

    def __init__(self, token: str, phone_number: str, channel: str) -> None:
        self.token = token
        self.phone_number = phone_number
        self.channel = channel
        super().__init__(
            "SMS verification required. Submit the code with login_2fa(). "
            "Do not call login() again; that sends a new SMS."
        )

    def as_dict(self) -> dict[str, str]:
        """Return the challenge as a JSON-serialisable dict.

        Keys are ``token``, ``phone_number``, and ``channel``, matching
        `resume_challenge()`. The dict contains the challenge token, so
        store it as a secret. The exception message does not include it.

        Returns
        -------
        dict[str, str]
            A new dict. Safe to pass to `json.dumps` and, later,
            `resume_challenge(**saved)`.
        """
        return {
            "token": self.token,
            "phone_number": self.phone_number,
            "channel": self.channel,
        }


class LoginAttemptsExceeded(AuthenticationError):
    """Spond has locked the account after too many login attempts.

    The API reports this as ``errorKey`` ``outOfLoginAttempts`` (code 1002).
    Further calls to `login()`, `resend_2fa()`, and `refresh_access_token()`
    on this client re-raise this error and do not contact the API. Create a
    new client after the lock expires.

    Attributes
    ----------
    error_key : str
        Always ``"outOfLoginAttempts"``.
    error_code : int
        Always ``1002``.
    details : dict
        Whitelisted diagnostic fields copied from the response, if any.
    """

    error_key = "outOfLoginAttempts"
    error_code = 1002

    def __init__(self, details: dict[str, Any] | None = None) -> None:
        self.details = dict(details or {})
        detail = f" {self.details}" if self.details else ""
        super().__init__(
            "Login locked after too many attempts "
            f"(errorKey={self.error_key}, code={self.error_code}). "
            "Wait for Spond to unlock the account. "
            f"This client will not retry login.{detail}"
        )


TwoFactorCodeProvider: TypeAlias = Callable[[TwoFactorRequired], str | Awaitable[str]]
"""Callable passed as `two_factor_code`. Receives the challenge and returns the SMS code.

May be a normal function or an async function.
"""
