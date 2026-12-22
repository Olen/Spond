"""Client for the Spond Club finance API.

Spond Club is the paid administration tier sold to clubs/teams alongside the
free consumer app. It exposes a separate API (`api.spond.com/club/v1/`) for
finance-flavoured data such as transactions/payments. Use the `SpondClub`
class for this API and `spond.spond.Spond` for everything else.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from pydantic import Field

from ._model import SpondModel
from .base import _SpondBase


class Transaction(SpondModel):
    """A payment in Spond Club."""

    uid: str = Field(alias="id")
    paid_at: datetime | None = None
    payment_name: str = ""
    paid_by_name: str = ""

    def __str__(self) -> str:
        return f"Transaction(uid={self.uid!r}, payment_name={self.payment_name!r})"


class SpondClub(_SpondBase):
    """Async client for the Spond Club finance API.

    Uses the same email/password credentials as the consumer API, but logs
    in separately: a consumer-API token is not accepted here. The user must
    belong to at least one Spond Club organisation and the `club_uid` passed
    to each method must be one they have access to. The `club_uid` here is
    distinct from the consumer-API `groupId`.

    Example
    -------
    ```python
    import asyncio
    from spond import club

    async def main() -> None:
        async with club.SpondClub(
            username="me@example.invalid", password="secret"
        ) as sc:
            txs = await sc.get_transactions(club_uid="ABCD1234...", max_items=50)
            for t in txs:
                print(t.paid_at, t.payment_name, t.paid_by_name)

    asyncio.run(main())
    ```
    """

    _API_BASE_URL: ClassVar = "https://api.spond.com/club/v1/"
    # The club API did not move to `auth2/login` with the core API.
    _LOGIN_PATH: ClassVar[str] = "login"
    # It is not known whether the club API has endpoints for SMS codes.
    _SUPPORTS_SMS_2FA: ClassVar[bool] = False
    _NOT_SUPPORTED: ClassVar[str] = (
        "SpondClub does not support SMS codes or refresh tokens."
    )

    def __init__(
        self, username: str, password: str, *, access_token: str | None = None
    ) -> None:
        """Construct a Spond Club client.

        Parameters
        ----------
        username : str
            Spond account email. Same credentials as the consumer API; the
            account must have access to at least one Spond Club organisation
            for the API calls to return data.
        password : str
            Spond account password. Accounts with SMS two-factor
            authentication are not supported.
        access_token : str, optional
            Club API token saved from an earlier login. Authenticated calls
            then skip `login()` until `self.token` is cleared.
        """
        super().__init__(
            username, password, self._API_BASE_URL, access_token=access_token
        )
        self.transactions: list[Transaction] | None = None

    @staticmethod
    def _access_token_from(login_result: dict) -> str | None:
        """Return the token from a club `/login` response, shaped
        `{"loginToken": "<token>"}`, or None when it has none."""
        token = login_result.get("loginToken")
        if isinstance(token, str) and token:
            return token
        return None

    async def login_2fa(self, code: str) -> None:
        """Not supported by the club API."""
        raise NotImplementedError(self._NOT_SUPPORTED)

    async def resend_2fa(self) -> None:
        """Not supported by the club API."""
        raise NotImplementedError(self._NOT_SUPPORTED)

    def resume_challenge(
        self, token: str, phone_number: str, channel: str = "sms"
    ) -> None:
        """Not supported by the club API."""
        raise NotImplementedError(self._NOT_SUPPORTED)

    async def refresh_access_token(self) -> None:
        """Not supported by the club API."""
        raise NotImplementedError(self._NOT_SUPPORTED)

    @_SpondBase.require_authentication
    async def get_transactions(
        self, club_uid: str, skip: int | None = None, max_items: int = 100
    ) -> list[Transaction]:
        """Retrieve transactions/payments for a Spond Club.

        Spond's transactions endpoint returns at most 25 records per request,
        so this method fetches several pages, until either `max_items` is
        reached or the server returns an empty page. The result is cached on
        `self.transactions`, and replaced by the next call.

        See `examples/transactions.py` for a usage example.

        Parameters
        ----------
        club_uid : str
            Identifier for the club. Note that this is **different** from the
            `groupId` used elsewhere in the Spond API — find it in the URL
            of the Spond Club web UI.
        skip : int, optional
            Number of transactions to skip, counted from the first. Defaults
            to none.
        max_items : int, optional
            Stop fetching once at least this many transactions are
            fetched. Defaults to 100. The final list may be slightly
            longer than `max_items` since the server returns pages of 25.

        Returns
        -------
        list[Transaction]
            The transactions. Empty list if the club has none.

        Raises
        ------
        SpondAPIError
            Raised when the request to the API fails.
        """
        url = f"{self.api_url}transactions"
        headers = {**self.auth_headers, "X-Spond-Clubid": club_uid}
        transactions: list[Transaction] = []

        while len(transactions) < max_items:
            params = None if skip is None else {"skip": skip}
            async with self._request("get", url, headers=headers, params=params) as r:
                page = await r.json()
            if not page:
                break
            transactions.extend(Transaction.model_validate(t) for t in page)
            skip = (skip or 0) + len(page)

        self.transactions = transactions
        return transactions
