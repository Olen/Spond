"""Shared base class for Spond API clients.

`_SpondBase` is the abstract parent of both `spond.spond.Spond` (consumer API)
and `spond.club.SpondClub` (Spond Club finance API). It owns the credentials,
the underlying aiohttp `ClientSession`, the access token, and the lazy login
flow used by the `require_authentication` decorator.

Password login is a single `POST auth2/login`. When the account uses SMS
two-factor authentication the response is a challenge, not an access token;
`login_2fa()` finishes it. The client does not post the password again on
its own, because each password login sends a new SMS and can lock the account.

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
from typing import Any, ClassVar, Concatenate, Literal, ParamSpec, TypeVar

import aiohttp

from spond import (
    AuthenticationError,
    JSONDict,
    LoginAttemptsExceeded,
    TwoFactorCodeProvider,
    TwoFactorRequired,
)

# Fields from a login response that are safe to surface in an
# `AuthenticationError` message. Anything outside this set (notably 2FA
# challenge tokens and `phoneNumber`) is dropped to avoid leaking
# sensitive data into application logs.
_SAFE_LOGIN_ERROR_FIELDS = ("error", "errorKey", "errorCode", "message")
_LOCKOUT_ERROR_KEY = "outOfLoginAttempts"
_LOCKOUT_ERROR_CODE = 1002

P = ParamSpec("P")
ResultT = TypeVar("ResultT")
ClientT = TypeVar("ClientT", bound="_SpondBase")


class _SpondBase(ABC):
    """Abstract base for Spond API clients.

    Subclasses provide the API base URL via the third constructor argument
    and inherit lazy authentication, the `auth_headers` property, the
    `require_authentication` decorator, and the login / SMS 2FA flow.
    """

    # Relative to `api_url`. Overridden where an API family logs in elsewhere.
    _LOGIN_PATH: ClassVar[str] = "auth2/login"
    _SUPPORTS_SMS_2FA: ClassVar[bool] = True

    def __init__(
        self,
        username: str,
        password: str,
        api_url: str,
        *,
        access_token: str | None = None,
        refresh_token: str | None = None,
        two_factor_code: TwoFactorCodeProvider | None = None,
        challenge_token: str | None = None,
        challenge_phone: str | None = None,
        challenge_channel: str = "sms",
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
            Called with the `TwoFactorRequired` challenge when SMS
            verification is required. May be synchronous or async; return
            the SMS code. When omitted, `login()` raises `TwoFactorRequired`
            and leaves the session open for `login_2fa()`.
        challenge_token : str, optional
            SMS challenge token saved from `TwoFactorRequired.as_dict()`.
            Requires `challenge_phone`. The password is not sent; call
            `login_2fa()` with the SMS code.
        challenge_phone : str, optional
            `phoneNumber` from that same challenge. Requires
            `challenge_token`.
        challenge_channel : str, optional
            Delivery channel for a restored challenge. Defaults to ``"sms"``.

        Raises
        ------
        ValueError
            Only one of `challenge_token` and `challenge_phone` was passed,
            or a restored challenge value is blank.
        """
        if (challenge_token is None) != (challenge_phone is None):
            raise ValueError(
                "challenge_token and challenge_phone must both be set "
                "to resume an SMS challenge."
            )
        restored = None
        if challenge_token is not None and challenge_phone is not None:
            restored = _validated_challenge(
                challenge_token, challenge_phone, challenge_channel
            )
        self.username = username
        self.password = password
        self.api_url = api_url
        self.clientsession = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
        self.token: str | None = access_token or None
        self.token_expiration: str | None = None
        self.refresh_token: str | None = refresh_token or None
        self.refresh_token_expiration: str | None = None
        self.two_factor_code = two_factor_code
        self._challenge_token: str | None = None
        self._challenge_phone: str | None = None
        self._challenge_channel: str | None = None
        self._login_lockout: LoginAttemptsExceeded | None = None
        self._login_task: asyncio.Task[None] | None = None
        if restored is not None:
            (
                self._challenge_token,
                self._challenge_phone,
                self._challenge_channel,
            ) = restored

    @property
    def auth_headers(self) -> dict[str, str]:
        """Headers required for authenticated requests: JSON content-type plus
        a Bearer token from `self.token`."""
        return {
            "content-type": "application/json",
            "Authorization": f"Bearer {self.token}",
        }

    @staticmethod
    def require_authentication(
        func: Callable[Concatenate[ClientT, P], Awaitable[ResultT]],
    ) -> Callable[Concatenate[ClientT, P], Coroutine[Any, Any, ResultT]]:
        """Decorator that calls `self.login()` before invoking `func` if the
        client is not yet authenticated.

        `TwoFactorRequired` propagates with the session left open so the
        caller can `login_2fa()`. While a challenge is pending, a later
        decorated call does not post the password again.

        On other `AuthenticationError`s (bad password, account lockout), the
        underlying aiohttp session is closed before re-raising. A wrong SMS
        code leaves the challenge in place and does not close the session,
        so `login_2fa()` can be tried again without a new SMS.
        """

        @functools.wraps(func)
        async def wrapper(self: ClientT, *args: P.args, **kwargs: P.kwargs) -> ResultT:
            if not self.token:
                try:
                    await self.login()
                except TwoFactorRequired:
                    raise
                except AuthenticationError as e:
                    # A rejected SMS code keeps the challenge. Closing the
                    # session here would force a new password login, and
                    # that login sends another SMS.
                    if not self._challenge_token and not self.clientsession.closed:
                        await self.clientsession.close()
                    raise e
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
        ValueError
            Raised when the request to the API fails.
        """
        send = getattr(self.clientsession, method)
        async with send(url, headers=headers or self.auth_headers, **kwargs) as r:
            await self._raise_if_failed(r)
            yield r

    @staticmethod
    async def _raise_if_failed(r: aiohttp.ClientResponse) -> None:
        """Raise `ValueError` with the status and body of a failed response."""
        if not r.ok:
            error_details = await r.text()
            raise ValueError(f"Request failed with status {r.status}: {error_details}")

    async def login(self) -> None:
        """Authenticate against the Spond API and store the access token.

        Posts ``{"email", "password"}`` to ``auth2/login`` once. Called
        automatically by the `require_authentication` decorator.

        Accounts without SMS two-factor authentication receive an
        `accessToken` and this method returns. Accounts with it receive a
        challenge; if `two_factor_code` is set, the code it returns is
        submitted via `login_2fa()`. Otherwise `TwoFactorRequired` is raised.

        This method does not retry. A second call while a challenge is
        pending (including one restored with `resume_challenge()` or the
        `challenge_token` constructor argument), or after
        `outOfLoginAttempts`, raises again without contacting the login
        endpoint. Concurrent calls share a single login attempt.

        Raises
        ------
        TwoFactorRequired
            The password was accepted and an SMS code is required.
        LoginAttemptsExceeded
            The account is locked (`outOfLoginAttempts`, code 1002).
        AuthenticationError
            The response did not include a usable access token.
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
        pending = self._pending_challenge()
        if pending is not None:
            await self._finish_pending_challenge(pending)
            return

        url = f"{self.api_url}{self._LOGIN_PATH}"
        result = await self._post_json(
            url, {"email": self.username, "password": self.password}
        )
        await self._accept_auth_result(result, complete_challenge=True)

    async def login_2fa(self, code: str) -> None:
        """Submit the SMS code for the challenge started by `login()`.

        Posts ``{"token", "code", "phoneNumber"}`` to ``auth2/2fa/verify``.
        `phoneNumber` is the value from the challenge, not a number supplied
        by the caller. The challenge may be the one `login()` just started
        or one restored with `resume_challenge()` / `challenge_token`.
        On success, stores the access token (and refresh token, when
        returned) the same way `login()` does.

        A rejected code leaves the challenge in place. Call `login_2fa()`
        again, or `resend_2fa()` for a new SMS. Do not call `login()` to
        retry: that starts a new challenge and sends another SMS.

        Parameters
        ----------
        code : str
            The SMS verification code.

        Raises
        ------
        AuthenticationError
            No challenge is pending, `code` is empty, or Spond rejected it.
        LoginAttemptsExceeded
            The account is locked.
        TwoFactorRequired
            The verify response is itself a new SMS challenge.
        """
        self._raise_if_login_blocked()
        if not isinstance(code, str):
            raise AuthenticationError(
                "SMS verification code must be a string. The current challenge "
                "was kept; call login_2fa() again with the code."
            )
        if not code.strip():
            raise AuthenticationError(
                "SMS verification code is empty. The current challenge was "
                "kept; call login_2fa() again with the code."
            )
        if not self._challenge_token or not self._challenge_phone:
            raise AuthenticationError(
                "No SMS verification in progress. Call login(), or restore a "
                "saved challenge with resume_challenge(), before login_2fa()."
            )

        url = f"{self.api_url}auth2/2fa/verify"
        result = await self._post_json(
            url,
            {
                "token": self._challenge_token,
                "code": code.strip(),
                "phoneNumber": self._challenge_phone,
            },
        )
        # complete_challenge is false so a renewed challenge is reported
        # instead of calling the code provider in a loop.
        await self._accept_auth_result(result, complete_challenge=False)

    async def resend_2fa(self) -> None:
        """Ask Spond to send another SMS for the current challenge.

        Posts ``{"token": <challenge token>}`` to ``auth2/2fa/resend``.
        Does not call `login()`. If the response carries a new challenge
        token (or phone number), later `login_2fa()` calls use that value.

        Raises
        ------
        AuthenticationError
            No challenge is pending, or the resend request failed.
        LoginAttemptsExceeded
            The account is locked.
        """
        self._raise_if_login_blocked()
        if not self._challenge_token:
            raise AuthenticationError(
                "No SMS verification in progress. Call login(), or restore a "
                "saved challenge with resume_challenge(), before resend_2fa()."
            )

        url = f"{self.api_url}auth2/2fa/resend"
        sent_token = self._challenge_token
        async with self.clientsession.post(url, json={"token": sent_token}) as r:
            status = r.status
            succeeded = r.ok
            result = await _read_json_object(r)
        self._raise_if_lockout_response(result)
        if not succeeded:
            raise AuthenticationError(
                f"Resend failed with status {status}. {_diagnostic_text(result)}"
            )
        if _is_auth_error(result) and not _is_sms_challenge(result):
            raise AuthenticationError(f"Resend failed. {_diagnostic_text(result)}")
        # The challenge may have been completed or replaced while waiting.
        if self._challenge_token == sent_token:
            self._apply_challenge_update(result)

    async def refresh_access_token(self) -> None:
        """Exchange `self.refresh_token` for a new access token.

        Posts ``{"value": <refresh token>}`` to ``auth2/login/refresh``.
        Does not fall back to `login()`, so a 2FA account is not sent a new
        SMS when the access token expires.

        On success, replaces `self.token`. When the response includes a new
        refresh token, replaces `self.refresh_token` too; otherwise the
        previous refresh token is kept.

        Raises
        ------
        AuthenticationError
            No refresh token is stored, or the response has no access token.
        LoginAttemptsExceeded
            The account is locked.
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
        self, token: str, phone_number: str, channel: str = "sms"
    ) -> None:
        """Store an SMS challenge captured on another client or process.

        Does not contact Spond, so the password is not sent and no new SMS
        is triggered. Continue with `await login_2fa(code)`.

        The arguments match `TwoFactorRequired.as_dict()`, so a saved
        challenge can be restored with `resume_challenge(**saved)`.

        Parameters
        ----------
        token : str
            Challenge token from the login response or from `as_dict()`.
        phone_number : str
            `phoneNumber` from that challenge (often masked).
        channel : str, optional
            Delivery channel. Defaults to ``"sms"``.

        Raises
        ------
        ValueError
            `token`, `phone_number`, or `channel` is missing or blank.
        """
        (
            self._challenge_token,
            self._challenge_phone,
            self._challenge_channel,
        ) = _validated_challenge(token, phone_number, channel)

    async def _finish_pending_challenge(self, pending: TwoFactorRequired) -> None:
        """Complete or re-raise a challenge without posting the password."""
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
            self._clear_challenge()
            return
        if _is_sms_challenge(result):
            if not self._SUPPORTS_SMS_2FA:
                raise AuthenticationError(
                    "This account uses SMS two-factor authentication, which is "
                    f"not supported by {type(self).__name__}."
                )
            self._store_challenge(result)
            pending = self._pending_challenge()
            if pending is None:  # pragma: no cover - store and pending share a check
                raise AuthenticationError("Login failed. SMS challenge was incomplete.")
            if complete_challenge:
                await self._finish_pending_challenge(pending)
                return
            raise pending
        # Raises AuthenticationError. A pending challenge is left untouched
        # so a rejected SMS code can be submitted again.
        self._extract_access_token(result)

    def _raise_if_login_blocked(self) -> None:
        """Re-raise a recorded lockout without calling the network."""
        if self._login_lockout is not None:
            raise LoginAttemptsExceeded(self._login_lockout.details)

    def _raise_if_lockout_response(self, result: dict) -> None:
        """Record and raise when the body is Spond's login lockout."""
        if not _is_lockout(result):
            return
        self._clear_challenge()
        self._login_lockout = LoginAttemptsExceeded(_safe_diagnostics(result))
        raise self._login_lockout

    def _pending_challenge(self) -> TwoFactorRequired | None:
        """Return the in-progress SMS challenge, if `login()` started one."""
        if not self._challenge_token or not self._challenge_phone:
            return None
        return TwoFactorRequired(
            token=self._challenge_token,
            phone_number=self._challenge_phone,
            channel=self._challenge_channel or "sms",
        )

    def _store_challenge(self, result: dict) -> None:
        """Remember the challenge fields required by verify and resend."""
        self._challenge_token = result["token"]
        self._challenge_phone = result["phoneNumber"]
        self._challenge_channel = result["channel"]

    def _clear_challenge(self) -> None:
        """Drop the challenge after a successful login or a lockout."""
        self._challenge_token = None
        self._challenge_phone = None
        self._challenge_channel = None

    def _apply_challenge_update(self, result: dict) -> None:
        """Keep the current challenge, overlaying any new fields from resend."""
        if _is_sms_challenge(result):
            self._store_challenge(result)
            return
        token = result.get("token")
        if isinstance(token, str) and token:
            self._challenge_token = token
        phone = result.get("phoneNumber")
        if isinstance(phone, str) and phone:
            self._challenge_phone = phone
        channel = result.get("channel")
        if isinstance(channel, str) and channel:
            self._challenge_channel = channel

    def _store_tokens(self, result: dict) -> None:
        """Save the bearer token and, when present, the refresh token."""
        self.token = self._extract_access_token(result)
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
        async with self.clientsession.post(url, json=payload) as response:
            return await _read_json_object(response)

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


def _validated_challenge(
    token: str, phone_number: str, channel: str
) -> tuple[str, str, str]:
    """Return a challenge triple, or raise ValueError if a part is unusable.

    Values are kept as given when they contain non-whitespace characters.
    They are not stripped, so a token is passed back to Spond unchanged.
    """
    if not isinstance(token, str) or not token.strip():
        raise ValueError("challenge token must be a non-empty string.")
    if not isinstance(phone_number, str) or not phone_number.strip():
        raise ValueError("challenge phone_number must be a non-empty string.")
    if not isinstance(channel, str) or not channel.strip():
        raise ValueError("challenge channel must be a non-empty string.")
    return token, phone_number, channel


def _is_sms_challenge(result: dict) -> bool:
    """True for the web client's SMS challenge body, with no access token."""
    token = result.get("token")
    phone = result.get("phoneNumber")
    channel = result.get("channel")
    return (
        isinstance(token, str)
        and bool(token)
        and isinstance(phone, str)
        and bool(phone)
        and isinstance(channel, str)
        and channel.lower() == "sms"
    )


def _is_lockout(result: dict) -> bool:
    """True when Spond reports `outOfLoginAttempts` / code 1002."""
    if result.get("errorKey") == _LOCKOUT_ERROR_KEY:
        return True
    for key in ("errorCode", "code"):
        value = result.get(key)
        if value == _LOCKOUT_ERROR_CODE or value == str(_LOCKOUT_ERROR_CODE):
            return True
    return False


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
    """Parse a JSON object body. An empty body is an empty dict."""
    try:
        parsed = await response.json(content_type=None)
    except (aiohttp.ContentTypeError, json.JSONDecodeError):
        return {}
    if parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise AuthenticationError(
            "Login failed. (no recognised diagnostic fields in response)"
        )
    return parsed
