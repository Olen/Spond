# Changelog

## 2.0.0b2

This is a beta. Install it with `pip install spond==2.0.0b2`.

These are the changes since 2.0.0b1. If you come from version 1, please read "Breaking changes" for 2.0.0b1, and [the migration guide](https://github.com/Olen/Spond/blob/v2/MIGRATION.md).

### Changed

- **A refused login is not tried again by every request.** If Spond refuses the login, for example because of a wrong password, later requests raise the same `AuthenticationError` without contacting Spond, since too many attempts lock the account. Call `login()` to try again. After an outage, the next request still logs in as before.
- Login requests no longer follow redirects, since they contain the password.
- If Spond answers a login with status 429 (too many requests), or a request for a new SMS fails, you get a `SpondAPIError` instead of an `AuthenticationError`.

### Fixed

- **Several `save()` or `invite()` calls at once on the same object** now run one after the other. Before, one of two invitations could be lost, and so could a value that was set back while it was being saved.
- `TwoFactorRequired` and `LoginAttemptsExceeded` can be copied and pickled.

### Documentation

- `min_start` and `max_start` in `get_events()` count from the meetup time, if an event has one. This is how Spond works, and it is not new.

### Please help us test

- Login with an SMS code, also with `resend_2fa()`. The code for this has been simplified since 2.0.0b1.
- The points listed for 2.0.0b1 below.

## 2.0.0b1

This is a beta. Install it with `pip install spond==2.0.0b1`.

Version 2 returns objects instead of dictionaries, and you change things with methods on the objects. **All code written for version 1 has to be changed.** [The migration guide](https://github.com/Olen/Spond/blob/v2/MIGRATION.md) shows how, step by step. To stay on version 1, pin `spond<2`.

```python
async with spond.Spond(username, password) as s:
    for event in await s.get_events():
        if "Training" in event.heading and event.location is None:
            await event.update(location=Location(feature="Sports hall"))
```

### Breaking changes

- **Methods return objects instead of dictionaries**, so `event["heading"]` is now `event.heading`.
- **Methods that change something are on the object itself**, so `s.update_event(uid, {"heading": "New"})` is now `event.update(heading="New")`.
- **`None` clears a field in `update()`.** In version 1, `None` kept the current value.
- **Arguments have new names**, to match the attributes, such as `group_uid` instead of `group_id`.
- **`get_events()` uses the time of day in its filters**, and the times must have a time zone. In version 1, only the date was used.
- **`pydantic` 2.14 or newer is required.**

### New

- **`save()`:** change several fields on an event, post or member, and save them in one request. Only the changes are sent, so it doesn't undo changes made by others.
- **`event.add_task()`:** add a task to an event.
- **`event.cancel()`:** cancel an event, with or without telling the members.
- **`post.delete()`:** delete a post.
- **`get_posts(polls=True)`:** read polls.
- **`async with`:** `async with Spond(...) as s:` closes the session for you. It also works with `SpondClub`.
- **`UnexpectedValueWarning`:** if Spond sends a value of another type than expected, that field is left empty, and you get this warning. The rest works as usual.
- **Error types:** `SpondAPIError` for failed requests, with `status` and `body`, and `EventNotFoundError`, `GroupNotFoundError` and `PersonNotFoundError` for lookups. These and `AuthenticationError` are all a `SpondError`. Code that catches `ValueError` or `KeyError` still works.

### Please help us test

Spond has no public documentation of its API, so the types are based on what we have seen. If you get an `UnexpectedValueWarning` or a `ValidationError`, please [open an issue](https://github.com/Olen/Spond/issues) with the message. It only has the names of the fields, not their contents.

We have not been able to test these with real people. Please tell us how it goes, also if it works:

- `event.invite()` when someone is already invited. They should stay invited.
- `event.change_response()`
- `event.cancel(notify=True)`
- `send_message()` and `chat.send()`
- `SpondClub.get_transactions()`

### Thanks

Thanks to @elliot-100, whose [Spond-classes](https://github.com/elliot-100/Spond-classes) showed that this was a good idea.

## 1.3.0

> [!WARNING]
> **Version 2 is out as a beta, and it breaks code written for version 1.** Groups, events and other results are objects instead of dictionaries, so `event["heading"]` becomes `event.heading`. See [what version 2 can do](https://github.com/Olen/Spond/blob/v2/README.md) and [how to move from version 1](https://github.com/Olen/Spond/blob/v2/MIGRATION.md).
>
> Pin `spond` to version 1 now, so that you don't get version 2 before you are ready:
>
> - `requirements.txt`: `spond<2`
> - `pyproject.toml`: `"spond<2"`
> - Command line: `pip install "spond<2"`

## 1.3.0b2

This is a beta. Install it with `pip install spond==1.3.0b2`.

These are the changes since 1.3.0b1. If you come from 1.2.1, please read "Breaking changes" for 1.3.0b1 as well.

### Changed

- **A refused login is not tried again by every call.** If Spond refuses the login, for example because of a wrong password, later calls raise the same `AuthenticationError` without contacting Spond, since too many attempts lock the account. Call `login()` to try again. After an outage, the next call still logs in as before.
- **Ids are checked.** An empty id, `.` and `..` raise `ValueError`, and special characters are escaped. Before, an id such as `../groups` changed which address was requested. `get_event("")` still raises `KeyError`.
- Login requests no longer follow redirects, since they contain the password.
- If Spond answers a login with status 429 (too many requests), or a request for a new SMS fails, you get a `SpondAPIError` instead of an `AuthenticationError`.

### New

- **Error types**, with the same names as in version 2. Code that catches `ValueError` or `KeyError` still works:

  | Error | Raised when | Also a |
  |---|---|---|
  | `SpondAPIError` | A request fails. The status is in `status` | `ValueError` |
  | `EventNotFoundError`, `GroupNotFoundError`, `PersonNotFoundError` | A lookup finds nothing | `KeyError` |
  | `SpondError` | All errors from this library, including `AuthenticationError` | |

- **`async with`** closes the session for you, also when something fails. It works for both `Spond` and `SpondClub`, and in version 2:

  ```python
  async with spond.Spond(username="me@example.invalid", password="secret") as s:
      groups = await s.get_groups()
  ```

- `TwoFactorRequired` and `LoginAttemptsExceeded` can be copied and pickled.

### Documentation

- The date filters in `get_events()` only use the date, and ignore the time. This is not new, but it was not documented. You can also pass a `date`.

### Please help us test

- Login with an SMS code, also with `resend_2fa()`. The code for this has been simplified since 1.3.0b1.
- The points listed for 1.3.0b1 below.

## 1.3.0b1

This is a beta. Install it with `pip install spond==1.3.0b1`.

This version has many new features, but also several changes that can affect your code. Please read "Breaking changes" before you upgrade from 1.2.1.

### Breaking changes

#### Requirements

- Python 3.11 or newer is required. 1.2.1 supported 3.10.
- `aiohttp` 3.14.4 or newer is required. 1.2.1 supported 3.8.5.

#### Failed requests raise an error

All methods now raise `ValueError` with the status and message from Spond if a request fails. Before, some of them returned something that looked like a normal result:

| Method | 1.2.1 returned |
|---|---|
| `get_groups()`, `get_profile()`, `get_messages()`, `send_message()`, `change_response()` | A dictionary with the error |
| `update_event()` | The list of events, as if the update had worked |
| `get_event_attendance_xlsx()` | The error message as `bytes`, as if it were a spreadsheet |
| `SpondClub.get_transactions()` | The transactions fetched so far, usually an empty list |

If you check the result for errors, catch the exception instead:

```python
# Before
groups = await s.get_groups()
if "error" in groups:
    ...

# Now
try:
    groups = await s.get_groups()
except ValueError as e:
    ...
```

#### Failed logins

- A refused login still raises `AuthenticationError`, but a server error during login now raises `ValueError` with the status.
- **The session stays open after a failed login**, so the client can be used again. Before, it was closed for you. Always close it yourself with `await s.clientsession.close()`, for example in a `finally` block.
- If your code ignores login errors and keeps calling, each call now tries to log in again. Too many attempts can lock the account, so stop when you get an `AuthenticationError`.

#### `update_event()`

- **It returns the updated event.** Before, it returned the list of events from before the update.
- **Empty values are used.** `""`, `[]`, `False` and `0` now replace the current value. Before, they were ignored. Fields that you leave out, or set to `None`, still keep their value. Check that your code doesn't send empty values by accident.
- **Unknown fields raise `ValueError`.** Before, they were ignored. This includes `recipients`. Use the new `invite_to_event()` instead.

#### `send_message()`

- **It returns the answer from Spond when you use `chat_id`.** Before, it returned a coroutine, and the message was not sent unless you awaited the result a second time. Remove the extra `await` if you have one.
- **Missing arguments raise `ValueError`.** Before, it returned a dictionary with an error.

#### `get_event()`

- **It always fetches the event from Spond.** Before, it looked in `s.events`, and fetched the first 100 events if that was empty. It now finds all events you have access to, and always the current version, but every call sends a request. It no longer fills `s.events`, and neither does `update_event()`.

#### `SpondClub.get_transactions()`

- Each call returns only the transactions it fetched, and replaces `sc.transactions`. Before, they were added to the ones from earlier calls, so calling it twice gave duplicates.

#### `AuthenticationError`

- The message only has the error fields from Spond, not the whole response, so that tokens and phone numbers don't end up in logs. Update your code if it reads other details from the message.
- Accounts with SMS two-factor authentication raise `TwoFactorRequired`, and locked accounts raise `LoginAttemptsExceeded`. Both are types of `AuthenticationError`, so existing code still catches them.

#### Type hints

The package now has type hints that tools such as `mypy` use, so they may report errors in your code that they could not see before. The methods that return lists are typed as `list`, not `list | None`. This is only a correction of the documentation: they return an empty list when there is nothing to return, as they did in 1.2.1.

### New

- **SMS two-factor authentication** with `login_2fa()` and `resend_2fa()`. You can also save the token and use it again, and renew it with `refresh_access_token()`. Not supported for `SpondClub` yet.
- **Events:** `create_event()` and `invite_to_event()`. Nobody is invited unless you ask for it.
- **Posts:** `create_post()`, `create_post_comment()` and `create_poll()`. `get_posts()` can read older posts with `max_timestamp` and `prev_id`.
- **Matches:** `get_lineups()` and `get_formations()`. `update_event()` can change match details.
- **Members:** `update_member()` and `get_members_xlsx()`.
- Support for Python 3.15.

### Fixed

- `SpondClub` can log in again.
- The message in `AuthenticationError` no longer includes tokens or phone numbers.

### Please help us test

We have not been able to test all of this ourselves. Please [open an issue](https://github.com/Olen/Spond/issues) and tell us how it goes, also if it works:

- `invite_to_event()` on an event where someone is already invited. They should stay invited.
- `create_poll()`
- `SpondClub.get_transactions()`

### Thanks

Thanks to @alistair0adams, @Bart274, @bjornnorman, @elliot-100, @esppet and @johnhegs for the code in this version, and to @amaurylekens, @dhomeier, @gbp, @TimCoates and @ytx96, who showed the way with earlier versions of some of it.
