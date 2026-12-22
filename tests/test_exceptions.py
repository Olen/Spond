"""Tests for the error types."""

from __future__ import annotations

import pickle

import pytest

from spond import (
    AuthenticationError,
    EventNotFoundError,
    GroupNotFoundError,
    LoginAttemptsExceeded,
    PersonNotFoundError,
    SpondAPIError,
    SpondError,
    TwoFactorRequired,
)


@pytest.mark.parametrize(
    "error",
    [
        AuthenticationError("Login failed."),
        TwoFactorRequired("TOKEN", "+47 *** 12", "sms"),
        LoginAttemptsExceeded(),
        SpondAPIError(500),
        EventNotFoundError("No event."),
        GroupNotFoundError("No group."),
        PersonNotFoundError("No person."),
    ],
)
def test_every_error_is_a_spond_error(error: Exception) -> None:
    assert isinstance(error, SpondError)


def test_api_error__still_caught_as_value_error() -> None:
    with pytest.raises(ValueError, match="status 403: No access"):
        raise SpondAPIError(403, "No access")


def test_api_error__message_without_body() -> None:
    assert str(SpondAPIError(502)) == "Request failed with status 502"


def test_api_error__survives_pickling() -> None:
    copy = pickle.loads(pickle.dumps(SpondAPIError(403, "No access")))

    assert copy.status == 403
    assert copy.body == "No access"


def test_not_found__still_caught_as_key_error() -> None:
    with pytest.raises(KeyError):
        raise EventNotFoundError("No event with id='ID1'.")


def test_not_found__message_has_no_extra_quotes() -> None:
    assert str(EventNotFoundError("No event.")) == "No event."
