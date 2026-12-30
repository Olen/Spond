"""Tests for the error types."""

from __future__ import annotations

import copy
import pickle
from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from collections.abc import Callable


def pickle_round_trip(error: Exception) -> Exception:
    return pickle.loads(pickle.dumps(error))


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
    copied = pickle.loads(pickle.dumps(SpondAPIError(403, "No access")))

    assert copied.status == 403
    assert copied.body == "No access"


def test_not_found__still_caught_as_key_error() -> None:
    with pytest.raises(KeyError):
        raise EventNotFoundError("No event with id='ID1'.")


def test_not_found__message_has_no_extra_quotes() -> None:
    assert str(EventNotFoundError("No event.")) == "No event."


@pytest.mark.parametrize("copy_error", [copy.copy, copy.deepcopy, pickle_round_trip])
def test_two_factor_required__can_be_copied(copy_error: Callable) -> None:
    error = TwoFactorRequired("TOKEN", "+47 *** 12", "sms")

    copied = copy_error(error)

    assert copied.as_dict() == error.as_dict()
    assert str(copied) == str(error)


@pytest.mark.parametrize("copy_error", [copy.copy, copy.deepcopy, pickle_round_trip])
def test_login_attempts_exceeded__can_be_copied(copy_error: Callable) -> None:
    error = LoginAttemptsExceeded({"message": "Try again later"})

    copied = copy_error(error)

    assert copied.details == {"message": "Try again later"}
    assert str(copied) == str(error)


def test_two_factor_required__does_not_show_the_token() -> None:
    error = TwoFactorRequired("SECRET_TOKEN", "+47 *** 12", "sms")

    assert "SECRET_TOKEN" not in repr(error)
    assert "SECRET_TOKEN" not in str(error)
