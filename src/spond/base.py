"""Shared base class for Spond API clients.

`_SpondBase` is the abstract parent of both `spond.spond.Spond` (consumer API)
and `spond.club.SpondClub` (Spond Club finance API). It owns the credentials,
the underlying aiohttp `ClientSession`, the access token, and the lazy login
flow used by the `require_authentication` decorator.

Password login is a single `POST auth2/login`. When the account uses two-factor
authentication the response is a challenge, not an access token; `login_2fa()`
finishes it. The client does not post the password again on its own, because
each password login sends a new 2FA code and can lock the account. For the same
reason, API calls do not try a refused login again.

Not intended to be instantiated directly — use a subclass.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
from abc import ABC
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import (
    Any,
    ClassVar,
    Concatenate,
    Literal,
    NamedTuple,
    ParamSpec,
    Self,
    TypeVar,
)
from urllib.parse import quote

import aiohttp

from spond import (
    AuthenticationError,
    JSONDict,
    LoginAttemptsExceeded,
    SpondAPIError,
    TwoFactorCodeProvider,
    TwoFactorRequired,
)

# Fields from a login response that are safe to surface in an
# `AuthenticationError` message. Anything outside this set (notably 2FA
# challenge tokens and `phoneNumber`) is dropped to avoid leaking
# sensitive data into application logs.
_SAFE_LOGIN_ERROR_FIELDS = ("error", "errorKey", "errorCode", "message")

P = ParamSpec("P")
ResultT = TypeVar("ResultT")
ClientT = TypeVar("ClientT", bound="_SpondBase")


class _Challenge(NamedTuple):
    """A 2FA challenge that is waiting for its code."""

    token: str
    phone_number: str | None
    channel: str
    email: str | None


class _SpondBase(ABC):
    """Abstract base for Spond API clients.

    Subclasses provide the API base URL via the third constructor argument
    and inherit lazy authentication, the `auth_headers` property, the
    `require_authentication` decorator, and the login / SMS 2FA flow.
    """

    # Relative to `api_url`. Overridden where an API family logs in elsewhere.
    _LOGIN_PATH: ClassVar[str] = "auth2/login"
    _SUPPORTS_2FA: ClassVar[bool] = True

    def __init__(
        self,
        username: str,
        password: str,
        api_url: str,
        *,
        access_token: str | None = None,
        refresh_token: str | None = None,
        two_factor_code: TwoFactorCodeProvider | None = None,
    ) -> None:
        """Initialise credentials and open the aiohttp session.

        Parameters
        ----------
        username : str
            Spond account email address.
        password : str
            Spond account password.
        api_url : str
            Base URL for the API family this client targets (consumer or
            club). Must end with a trailing slash so relative paths can be
            concatenated.
        access_token : str, optional
            Bearer token saved from an earlier login. When set, authenticated
            calls skip `login()` until `self.token` is cleared.
        refresh_token : str, optional
            Refresh token to exchange via `refresh_access_token()`. A
            successful login also stores the refresh token from the response
            when one is present.
        two_factor_code : callable, optional
            Called with the `TwoFactorRequired` challenge when SMS or email
            verification is required. May be synchronous or async; return
            the 2FA code. When omitted, `login()` raises `TwoFactorRequired`
            so the code can be submitted with `login_2fa()`.
        """
        self.username = username
        self.password = password
        self.api_url = api_url
        self.clientsession = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
        self.token: str | None = access_token or None
        self.token_expiration: str | None = None
        self.refresh_token: str | None = refresh_token or None
        self.refresh_token_expiration: str | None = None
        self.two_factor_code = two_factor_code
        self._challenge: _Challenge | None = None
        self._login_lockout: LoginAttemptsExceeded | None = None
        self._refused_login: str | None = None
        self._login_task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Stop a login that is still running, and close the session."""
        if self._login_task is not None:
            self._login_task.cancel()
        try:
            if self._login_task is not None:
                await asyncio.wait([self._login_task])
        finally:
            await self.clientsession.close()

    @property
    def auth_headers(self) -> dict[str, str]:
        """Headers required for authenticated requests: JSON content-type plus
        a Bearer token from `self.token`."""
        return {
            "content-type": "application/json",
            "Authorization": f"Bearer {self.token}",
        }

    def _url(self, *parts: str) -> str:
        """Return the address made of `parts`, for example `sponds/{uid}`.

        Special characters are escaped, so an id can't change which address is
        requested.
        """
        for part in parts:
            if part in ("", ".", ".."):
                raise ValueError(f"{part!r} is not a valid id.")
        return self.api_url + "/".join(quote(part, safe="") for part in parts)

    @staticmethod
    def require_authentication(
        func: Callable[Concatenate[ClientT, P], Awaitable[ResultT]],
    ) -> Callable[Concatenate[ClientT, P], Coroutine[Any, Any, ResultT]]:
        """Decorator that calls `self.login()` before invoking `func` if the
        client is not yet authenticated.

        If Spond has refused the login, this raises the same error again
        without a new attempt, since too many attempts lock the account. Call
        `login()` to try again. After other failures, the next call logs in.
        """

        @functools.wraps(func)
        async def wrapper(self: ClientT, *args: P.args, **kwargs: P.kwargs) -> ResultT:
            if not self.token:
                self._raise_if_login_refused()
                await self.login()
            return await func(self, *args, **kwargs)

        return wrapper

    @asynccontextmanager
    async def _request(
        self,
        method: Literal["get", "post", "put"],
        url: str,
        *,
        headers: dict[str, str] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> AsyncIterator[aiohttp.ClientResponse]:
        """Send a request with `auth_headers`, unless other `headers` are given.

        Raises
        ------
        SpondAPIError
            Raised when the request to the API fails.
        """
        send = getattr(self.clientsession, method)
        async with send(url, headers=headers or self.auth_headers, **kwargs) as r:
            await self._raise_if_failed(r)
            yield r

    @staticmethod
    async def _raise_if_failed(r: aiohttp.ClientResponse) -> None:
        """Raise `SpondAPIError` with the status and body of a failed response."""
        if not r.ok:
            error_details = await r.text()
            raise SpondAPIError(r.status, error_details)

    async def login(self) -> None:
        """Authenticate against the Spond API and store the access token.

        Posts ``{"email", "password"}`` to the login endpoint once. Called
        automatically by the `require_authentication` decorator.

        When two-factor authentication is not required, accounts receive an
        `accessToken` and this method returns. When 2FA is required, accounts
        receive a challenge; if `two_factor_code` is set, the code it returns
        is submitted via `login_2fa()`. Otherwise `TwoFactorRequired` is
        raised.

        This method does not retry. After a refused login, such as a wrong
        password, API calls raise the same error until this method is called
        again.

        A second call while a challenge is pending (including one restored with
        `resume_challenge()`), or after `outOfLoginAttempts`, raises again
        without contacting the login endpoint. Create a new client to start
        over, for example when the challenge has expired. Concurrent calls
        share a single login attempt.

        Raises
        ------
        TwoFactorRequired
            The password was accepted and an SMS code is required.
        LoginAttemptsExceeded
            The account is locked (`outOfLoginAttempts`, code 1002).
        AuthenticationError
            The response did not include a usable access token.
        SpondAPIError
            The request failed, for example during an outage at Spond. The
            client can be used again.
        """
        if self._login_task is None:
            self._login_task = asyncio.create_task(self._login())
            self._login_task.add_done_callback(self._clear_login_task)
        # Shielded, so a cancelled caller does not cancel the login for others.
        await asyncio.shield(self._login_task)

    def _clear_login_task(self, task: asyncio.Task[None]) -> None:
        """Allow a new login attempt once the shared one has finished."""
        self._login_task = None
        if not task.cancelled():
            task.exception()  # Avoids a warning if every caller was cancelled.

    async def _login(self) -> None:
        """Perform the login that concurrent `login()` calls share."""
        self._raise_if_login_blocked()
        if self._challenge is not None:
            await self._finish_challenge(self._challenge)
            return

        self._refused_login = None
        url = f"{self.api_url}{self._LOGIN_PATH}"
        result = await self._post_json(
            url, {"email": self.username, "password": self.password}
        )
        try:
            await self._accept_auth_result(result, complete_challenge=True)
        except AuthenticationError as error:
            self._refused_login = str(error)
            raise

    async def login_2fa(self, code: str) -> None:
        """Submit the 2FA code for the challenge started by `login()`.

        Posts ``{"token", "code", "phoneNumber"}`` to ``auth2/2fa/verify``.
        `phoneNumber` is the value from the challenge, not a number supplied
        by the caller. The challenge may be the one `login()` just started
        or one restored with `resume_challenge()`.
        On success, stores the access token (and refresh token, when
        returned) the same way `login()` does.

        A rejected code leaves the challenge in place. Call `login_2fa()`
        again, or `resend_2fa()` for a new 2FA code.

        Parameters
        ----------
        code : str
            The 2FA verification code.

        Raises
        ------
        AuthenticationError
            No challenge is pending, `code` is empty, or Spond rejected it.
        LoginAttemptsExceeded
            The account is locked.
        TwoFactorRequired
            The verify response is itself a new 2FA challenge.
        SpondAPIError
            The request failed, for example during an outage at Spond.
        """
        self._raise_if_login_blocked()
        if not isinstance(code, str):
            raise AuthenticationError(
                "2FA verification code must be a string. The current challenge "
                "was kept; call login_2fa() again with the code."
            )
        if not code.strip():
            raise AuthenticationError(
                "2FA verification code is empty. The current challenge was "
                "kept; call login_2fa() again with the code."
            )
        if self._challenge is None:
            raise AuthenticationError(
                "No 2FA verification in progress. Call login(), or restore a "
                "saved challenge with resume_challenge(), before login_2fa()."
            )

        token_dict = {
            "token": self._challenge.token,
            "code": code.strip(),
        }
        if self._challenge.channel == "sms":
            token_dict |= {"phoneNumber": self._challenge.phone_number}
        if self._challenge.channel == "email":
            token_dict |= {"email": self._challenge.email}

        url = f"{self.api_url}auth2/2fa/verify"
        result = await self._post_json(url, token_dict)

        # complete_challenge is false so a renewed challenge is reported
        # instead of calling the code provider in a loop.
        await self._accept_auth_result(result, complete_challenge=False)

    async def resend_2fa(self) -> None:
        """Ask Spond to send another 2FA code for the current challenge.

        Posts ``{"token": <challenge token>}`` to ``auth2/2fa/resend``.
        Does not call `login()`. If the response carries a new challenge
        token (or phone number), later `login_2fa()` calls use that value.

        Raises
        ------
        AuthenticationError
            No challenge is pending, or Spond refused to send a new code.
        LoginAttemptsExceeded
            The account is locked.
        SpondAPIError
            The request failed, for example during an outage at Spond.
        """
        self._raise_if_login_blocked()
        if self._challenge is None:
            raise AuthenticationError(
                "No 2FA verification in progress. Call login(), or restore a "
                "saved challenge with resume_challenge(), before resend_2fa()."
            )

        url = f"{self.api_url}auth2/2fa/resend"
        sent_token = self._challenge.token
        async with self.clientsession.post(
            url, json={"token": sent_token}, allow_redirects=False
        ) as r:
            status = r.status
            succeeded = r.ok
            result = await self._read_login_response(r)
        self._raise_if_lockout_response(result)
        if not succeeded:
            raise AuthenticationError(
                f"Resend failed with status {status}. {_diagnostic_text(result)}"
            )
        if _is_auth_error(result) and _challenge_from(result) is None:
            raise AuthenticationError(f"Resend failed. {_diagnostic_text(result)}")
        # The challenge may have been completed or replaced while waiting.
        if self._challenge is not None and self._challenge.token == sent_token:
            self._challenge = _updated_challenge(self._challenge, result)

    async def refresh_access_token(self) -> None:
        """Exchange `self.refresh_token` for a new access token.

        Posts ``{"value": <refresh token>}`` to ``auth2/login/refresh``.
        Does not fall back to `login()`, so a 2FA account is not sent a new
        2FA code when the access token expires.

        On success, replaces `self.token`. When the response includes a new
        refresh token, replaces `self.refresh_token` too; otherwise the
        previous refresh token is kept.

        Raises
        ------
        AuthenticationError
            No refresh token is stored, or the response has no access token.
        LoginAttemptsExceeded
            The account is locked.
        SpondAPIError
            The request failed, for example during an outage at Spond.
        """
        self._raise_if_login_blocked()
        if not self.refresh_token:
            raise AuthenticationError(
                "No refresh token stored. Log in, or pass refresh_token= "
                "when constructing the client."
            )
        url = f"{self.api_url}auth2/login/refresh"
        result = await self._post_json(url, {"value": self.refresh_token})
        await self._accept_auth_result(result, complete_challenge=False)

    def resume_challenge(
        self,
        token: str,
        phone_number: str | None = None,
        channel: str = "sms",
        email: str | None = None,
    ) -> None:
        """Store a 2FA challenge captured on another client or process.

        Does not contact Spond, so the password is not sent and no new 2FA
        is triggered. Continue with `await login_2fa(code)`.

        The arguments match `TwoFactorRequired.as_dict()`, so a saved
        challenge can be restored with `resume_challenge(**saved)`.

        Parameters
        ----------
        token : str
            Challenge token from the login response or from `as_dict()`.
        phone_number : str, optional
            `phoneNumber` from that challenge (often masked). Must be included
            if `channel` is ``"sms"``.
        channel : str, optional
            Delivery channel. Defaults to ``"sms"``. ``"email"`` is also valid.
        email : str, optional
            `email` from that challenge (often masked). Must be included if
            `channel` is ``"email"``.

        Raises
        ------
        ValueError
            `token` is missing or blank, `channel` is ``"sms"`` and
            `phoneNumber` is missing or blank, or `channel` is ``"email"``
            and `email` is missing or blank.
            `token`, `phone_number`, or `channel` is missing or blank.
        """

        challenge = _Challenge(token, phone_number, channel, email)
        required_items = ("token", "channel")
        for name, value in challenge._asdict().items():
            if name in required_items and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(f"challenge {name} must be a non-empty string.")
            if challenge.channel not in ("sms", "email"):
                raise ValueError(
                    f"challenge channel must be 'sms' or 'email', not {challenge.channel}."
                )
            if challenge.channel == "sms":
                if (
                    not isinstance(challenge.phone_number, str)
                    or not challenge.phone_number.strip()
                ):
                    raise ValueError(
                        f"challenge phone_number is required when channel is 'sms'"
                    )
                if challenge.email is not None:
                    raise ValueError(
                        f"challenge email must be None when channel is 'sms'"
                    )
            if challenge.channel == "email":
                if not isinstance(challenge.email, str) or not challenge.email.strip():
                    raise ValueError(
                        f"challenge email is required when channel is 'email'"
                    )
                if challenge.phone_number is not None:
                    raise ValueError(
                        f"challenge phone_number must be None when channel is 'email'"
                    )

        self._challenge = challenge

    async def _finish_challenge(self, challenge: _Challenge) -> None:
        """Submit the code from `two_factor_code`, or raise when it is not set."""
        pending = TwoFactorRequired(*challenge)
        if self.two_factor_code is None:
            raise pending
        code = self.two_factor_code(pending)
        if inspect.isawaitable(code):
            code = await code
        await self.login_2fa(code)

    async def _accept_auth_result(
        self, result: dict, *, complete_challenge: bool
    ) -> None:
        """Store tokens, or raise the challenge / lockout / generic error."""
        self._raise_if_lockout_response(result)
        if self._access_token_from(result) is not None:
            self._store_tokens(result)
            self._challenge = None
            return
        challenge = _challenge_from(result)
        if challenge is not None:
            if not self._SUPPORTS_2FA:
                raise AuthenticationError(
                    "Two-factor authentication is required, but it is "
                    f"not supported by {type(self).__name__}."
                )
            self._challenge = challenge
            if complete_challenge:
                await self._finish_challenge(challenge)
                return
            raise TwoFactorRequired(*challenge)
        # Raises AuthenticationError. A pending challenge is left untouched
        # so a rejected SMS code can be submitted again.
        self._extract_access_token(result)

    def _raise_if_login_blocked(self) -> None:
        """Re-raise a recorded lockout without calling the network."""
        if self._login_lockout is not None:
            raise LoginAttemptsExceeded(self._login_lockout.details)

    def _raise_if_login_refused(self) -> None:
        """Raise a refused login again, without calling the network.

        `login()` handles a pending SMS challenge and a lockout itself.
        """
        if self._challenge is not None or self._login_lockout is not None:
            return
        if self._refused_login is not None:
            raise AuthenticationError(self._refused_login)

    def _raise_if_lockout_response(self, result: dict) -> None:
        """Record and raise when the body is Spond's login lockout."""
        if not _is_lockout(result):
            return
        self._challenge = None
        self._login_lockout = LoginAttemptsExceeded(_safe_diagnostics(result))
        raise self._login_lockout

    def _store_tokens(self, result: dict) -> None:
        """Save the bearer token and, when present, the refresh token."""
        self.token = self._extract_access_token(result)
        self._refused_login = None
        access = result.get("accessToken")
        expiration = access.get("expiration") if isinstance(access, dict) else None
        self.token_expiration = expiration if isinstance(expiration, str) else None
        refresh = result.get("refreshToken")
        if not isinstance(refresh, dict):
            return
        refresh_token = refresh.get("token")
        if isinstance(refresh_token, str) and refresh_token:
            self.refresh_token = refresh_token
            refresh_expiration = refresh.get("expiration")
            self.refresh_token_expiration = (
                refresh_expiration if isinstance(refresh_expiration, str) else None
            )

    async def _post_json(self, url: str, payload: dict) -> dict:
        """POST JSON and return the object body, or ``{}`` when there is none."""
        async with self.clientsession.post(
            url, json=payload, allow_redirects=False
        ) as response:
            return await self._read_login_response(response)

    @staticmethod
    async def _read_login_response(response: aiohttp.ClientResponse) -> dict:
        """Return the object body of a login response, also of a refused login.

        Raises
        ------
        SpondAPIError
            The request failed, and the body does not explain why.
        """
        # The body is left out of the errors, as it may contain tokens.
        # Redirects are refused, as they could send the password elsewhere.
        if response.status >= 500 or 300 <= response.status < 400:
            raise SpondAPIError(response.status)
        result = await _read_json_object(response)
        if response.ok or _is_lockout(result):
            return result
        # Spond explains a refused login in the body.
        if not result or response.status == HTTPStatus.TOO_MANY_REQUESTS:
            raise SpondAPIError(response.status)
        return result

    @staticmethod
    def _access_token_from(login_result: JSONDict) -> str | None:
        """Return the bearer string, or None when the body has no access token."""
        access = login_result.get("accessToken")
        if isinstance(access, dict):
            token = access.get("token")
            if isinstance(token, str) and token:
                return token
        return None

    @classmethod
    def _extract_access_token(cls, login_result: JSONDict) -> str:
        """Pull the access-token string out of a `/auth2/login` response.

        The response shape is
        `{"accessToken": {"token": "<JWT>", "expiration": "..."}, ...}`.
        This helper validates that shape and returns the bearer string used
        for subsequent API calls.

        Parameters
        ----------
        login_result : dict
            Parsed JSON body from the login endpoint.

        Returns
        -------
        str
            The bearer-token string.

        Raises
        ------
        AuthenticationError
            The response is malformed or doesn't carry a usable token (e.g.
            wrong credentials, or an unexpected body). SMS 2FA challenges
            and the `outOfLoginAttempts` lockout are handled before this
            helper runs.
        """
        token = cls._access_token_from(login_result)
        if token is not None:
            return token
        raise AuthenticationError(f"Login failed. {_diagnostic_text(login_result)}")


def _non_empty_string(result: dict, key: str) -> str | None:
    """Return `result[key]` if it is a string with content, or None."""
    value = result.get(key)
    if isinstance(value, str) and value:
        return value
    return None


def _challenge_from(result: dict) -> _Challenge | None:
    """Return the 2FA challenge in a login response, or None if it has none."""
    token = _non_empty_string(result, "token")
    channel = _non_empty_string(result, "channel")
    phone_number = _non_empty_string(result, "phoneNumber")
    email = _non_empty_string(result, "email")
    if token is None or channel is None:
        return None
    if channel.lower() not in ("sms", "email"):
        return None
    if channel == "sms" and (phone_number is None or email is not None):
        return None
    if channel == "email" and (email is None or phone_number is not None):
        return None
    return _Challenge(token, phone_number, channel, email)


def _updated_challenge(challenge: _Challenge, result: dict) -> _Challenge:
    """Return `challenge` with any new values from a resend response."""
    channel = _non_empty_string(result, "channel") or challenge.channel
    if channel == "sms":
        phone_number = (
            _non_empty_string(result, "phoneNumber") or challenge.phone_number
        )
    else:
        phone_number = None
    if channel == "email":
        email = _non_empty_string(result, "email") or challenge.email
    else:
        email = None
    return _Challenge(
        token=_non_empty_string(result, "token") or challenge.token,
        phone_number=phone_number,
        channel=channel,
        email=email,
    )


def _is_lockout(result: dict) -> bool:
    """True when Spond reports `outOfLoginAttempts` / code 1002."""
    if result.get("errorKey") == LoginAttemptsExceeded.error_key:
        return True
    lockout_codes = (
        LoginAttemptsExceeded.error_code,
        str(LoginAttemptsExceeded.error_code),
    )
    return any(result.get(key) in lockout_codes for key in ("errorCode", "code"))


def _is_auth_error(result: dict) -> bool:
    """True when the body carries a login error field rather than a token."""
    return any(key in result for key in ("error", "errorKey", "errorCode"))


def _safe_diagnostics(result: dict) -> dict[str, Any]:
    """Copy whitelisted error fields. Challenge tokens are not included.

    A numeric ``code`` is included when ``errorCode`` is absent, because
    the lockout is sometimes reported as ``code: 1002``.
    """
    safe: dict[str, Any] = {
        key: result[key] for key in _SAFE_LOGIN_ERROR_FIELDS if key in result
    }
    if "code" in result and "errorCode" not in safe:
        safe["code"] = result["code"]
    return safe


def _diagnostic_text(result: dict) -> dict[str, Any] | str:
    """Whitelisted error fields, or a placeholder when the body has none."""
    return _safe_diagnostics(result) or "(no recognised diagnostic fields in response)"


async def _read_json_object(response: aiohttp.ClientResponse) -> dict:
    """Parse a JSON object body. Any other body is an empty dict."""
    try:
        parsed = await response.json(content_type=None)
    except (aiohttp.ContentTypeError, json.JSONDecodeError):
        return {}
    if isinstance(parsed, dict):
        return parsed
    return {}
