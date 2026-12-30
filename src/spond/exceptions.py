"""The errors raised by this library.

They are all a `SpondError`, and can be imported directly from `spond`. Wrong
arguments raise `ValueError`, and connection problems raise the errors from
`aiohttp`.

```python
from spond import SpondAPIError

try:
    groups = await s.get_groups()
except SpondAPIError as e:
    print(e.status)
```
"""

from typing import Any, Self


class SpondError(Exception):
    """Base class for the errors raised by this library."""


class SpondAPIError(SpondError, ValueError):
    """Raised when a request to Spond fails.

    Attributes
    ----------
    status : int
        HTTP status of the response.
    body : str
        Body of the response. Empty for login requests, as it may contain
        tokens.
    """

    def __init__(self, status: int, body: str = "") -> None:
        self.status = status
        self.body = body
        super().__init__(status, body)

    def __str__(self) -> str:
        message = f"Request failed with status {self.status}"
        if self.body:
            return f"{message}: {self.body}"
        return message


class ChangesNotSavedError(SpondError):
    """Raised by `save()` when Spond ignored some of the changes.

    The other changes are saved.

    Attributes
    ----------
    fields : list[str]
        Names of the fields that were not changed.
    """

    def __init__(self, fields: list[str]) -> None:
        self.fields = fields
        super().__init__(fields)

    def __str__(self) -> str:
        return f"Spond ignored the changes to: {', '.join(self.fields)}"


class UnexpectedValueWarning(UserWarning):
    """Shown when Spond sends a value of another type than expected.

    The field is left empty, and can't be saved. The rest works as usual.
    """


class SpondNotFoundError(SpondError, KeyError):
    """Base class for the errors raised when a lookup finds nothing."""

    def __str__(self) -> str:
        # `KeyError` would put quotes around the message.
        return Exception.__str__(self)


class EventNotFoundError(SpondNotFoundError):
    """Raised when there is no event with the given id."""


class GroupNotFoundError(SpondNotFoundError):
    """Raised when the user has no group with the given id."""


class PersonNotFoundError(SpondNotFoundError):
    """Raised when no member or guardian matches."""


class AuthenticationError(SpondError):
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

    Calling `login()` again while this challenge is pending raises it again,
    without sending the password or a new SMS. If the challenge has expired,
    create a new client to start over.

    The challenge token and phone number are available as attributes.
    They are omitted from the exception message so a log of the message
    does not record them.

    `as_dict()` returns the same fields as a JSON-serialisable dict. Pass
    them to `resume_challenge()` on a new client to continue there.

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
            "SMS verification required. Submit the code with login_2fa(), "
            "or ask for a new one with resend_2fa()."
        )

    def __reduce__(self) -> tuple[type[Self], tuple[str, str, str]]:
        # Makes `pickle` and `copy` work, without the token in `args` and `repr()`.
        return type(self), (self.token, self.phone_number, self.channel)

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
    Further calls to `login()`, `login_2fa()`, `resend_2fa()` and
    `refresh_access_token()` on this client re-raise this error and do not
    contact the API. Create a new client after the lock expires.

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

    def __reduce__(self) -> tuple[type[Self], tuple[dict[str, Any]]]:
        # Makes `pickle` and `copy` keep `details`.
        return type(self), (self.details,)
