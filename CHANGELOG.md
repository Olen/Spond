# Changelog

## 2.0.0b1

### Breaking changes

- `pydantic` 2.14 or newer is required.
- **Methods return objects instead of dictionaries.** Use attributes instead of keys:

  | Version 1 | Version 2 |
  |---|---|
  | `event["heading"]` | `event.heading` |
  | `event["id"]` | `event.uid` |
  | `event["startTimestamp"]` (text) | `event.start_time` (a `datetime`) |
  | `event["responses"]["acceptedIds"]` | `event.responses.accepted_uids` |
  | `member["firstName"]` | `member.first_name` |
  | `member["subGroups"]`, `member["roles"]` | `member.subgroup_uids`, `member.role_uids` |
  | `member["fields"]` | `member.custom_fields` |
  | `event.get("description")` | `event.description` |
  | `"location" in event` | `event.location is not None` |
  | `event["recipients"]["group"]["id"]` | `event.group_uid` |

  Attributes always exist. If Spond has no value, they are `None` or empty. `model_dump(mode="json", exclude_unset=True)` on any of the objects returns a dictionary with the old names.

  A few less used values are still dictionaries with Spond's own names, for example `event.recipients`, `event.tasks` and `post.poll`.
- **Methods that change something are now on the object itself:**

  | Version 1 | Version 2 |
  |---|---|
  | `s.update_event(uid, {"heading": "New"})` | `event.update(heading="New")` |
  | `s.invite_to_event(uid, member_ids)` | `event.invite(member_uids)` |
  | `s.change_response(uid, member_id, {"accepted": "true"})` | `event.change_response(member_uid, accepted=True)` |
  | `s.get_event_attendance_xlsx(uid)` | `event.get_attendance_xlsx()` |
  | `s.get_lineups(uid)` | `match.get_lineups()` |
  | `s.create_post_comment(post_id, text)` | `post.add_comment(text)` |
  | `s.update_member(group_id, member)` | `member.save()` |
  | `s.get_members_xlsx(group_id)` | `group.get_members_xlsx()` |
  | `s.send_message(text, user, group_uid)` | `person.send_message(text)`, with `person = await s.get_person(user)` |
  | `s.send_message(text, chat_id=chat_id)` | `chat.send(text)` |

  - Get the object first, for example with `event = await s.get_event(uid)`.
  - The methods update the object, and return nothing. The exceptions are the `get_...()` methods, and `add_comment()`, which returns the new comment.
  - Only a `Match` has `get_lineups()`. Check with `isinstance(event, Match)`.
  - `send_message()` uses the group the person was found in. `get_person()` uses the first group with that person. To choose the group, find the member in `(await s.get_group(group_uid)).members`.
- **Arguments have new names**, to match the attributes: `group_uid`, `subgroup_uid`, `member_uids`, `prev_uid` and `club_uid` instead of `group_id`, `subgroup_id`, `member_ids`, `prev_id` and `club_id`. `create_event()` has `start_time` and `end_time` instead of `start` and `end`.
- **`get_events()` uses the time of day in its filters.** In version 1, only the date was used. The times must be timezone-aware, for example `datetime.now(UTC)`.
- **`None` clears a field in `update()`.** In version 1, `None` kept the current value. Leave the field out to keep it.

### New

- **`save()`:** change several fields on an event, post or member, and save them in one request. Only the changes are sent, so it doesn't undo changes made by others.
- **`event.cancel()`:** cancel an event, with or without telling the members.
- **`post.delete()`:** delete a post.
- **`get_posts(polls=True)`:** read polls.
- **`async with`:** `async with Spond(...) as s:` closes the session for you. It also works with `SpondClub`.
- **`UnexpectedValueWarning`:** if Spond sends a value of another type than expected, that field is left empty, and you get this warning. The rest works as usual.
- **Error types:** `SpondAPIError` for failed requests, with `status` and `body`, and `EventNotFoundError`, `GroupNotFoundError` and `PersonNotFoundError` for lookups. These and `AuthenticationError` are all a `SpondError`. Code that catches `ValueError` or `KeyError` still works.

## 1.3.0

> [!WARNING]
> **Version 2.0 is coming, and it will break existing code.** Groups, events and other results will be objects instead of dictionaries, so `event["heading"]` becomes `event.heading`.
>
> Pin `spond` to version 1 now, so that you don't get 2.0 before you are ready:
>
> - `requirements.txt`: `spond<2`
> - `pyproject.toml`: `"spond<2"`
> - Command line: `pip install "spond<2"`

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
