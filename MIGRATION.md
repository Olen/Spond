# Moving from version 1 to version 2

All code written for version 1 has to be changed, but most of the changes are simple. This guide shows them in the order we suggest you make them.

- **Not ready yet?** Pin `spond<2` in your requirements. Version 1 still gets fixes.
- **On 1.2 or older?** Read [the section about older versions](#from-12-or-older) too.
- [The README](https://github.com/Olen/Spond/blob/v2/README.md) describes everything version 2 can do.

## In short

1. [Install version 2](#1-install-version-2).
2. [Use `async with`](#2-use-async-with).
3. [Use attributes instead of keys](#3-use-attributes-instead-of-keys).
4. [Call methods on the objects](#4-call-methods-on-the-objects).
5. [Rename arguments](#5-rename-arguments), and give times a time zone.
6. [Check how you handle errors](#6-check-how-you-handle-errors).
7. [Test it](#7-test-it), before you let it change anything.

A small script before and after:

```python
# Version 1
s = spond.Spond(username=username, password=password)
events = await s.get_events(group_id=group_id)
for event in events:
    if "location" not in event:
        await s.update_event(event["id"], {"description": "Place to be decided"})
    print(event["heading"], event["startTimestamp"], len(event["responses"]["acceptedIds"]))
await s.clientsession.close()
```

```python
# Version 2
async with spond.Spond(username=username, password=password) as s:
    events = await s.get_events(group_uid=group_uid)
    for event in events:
        if event.location is None:
            await event.update(description="Place to be decided")
        print(event.heading, event.start_time, len(event.responses.accepted_uids))
```

## 1. Install version 2

`pip install spond` installs version 2 when it is released. During the beta, use `pip install --pre spond`.

You need Python 3.11 or newer. `pydantic` 2.14 or newer is installed too. If your project uses an older `pydantic`, you have to upgrade it first.

## 2. Use `async with`

```python
async with spond.Spond(username=username, password=password) as s:
    groups = await s.get_groups()
```

This closes the connection for you, also after an error. The old way, with `await s.clientsession.close()`, still works.

## 3. Use attributes instead of keys

The `get_...()` and `create_...()` methods return objects. The names follow a few rules:

- `camelCase` becomes `snake_case`: `firstName` is `first_name`.
- `id` is `uid`, and names that end in `Id` or `Ids` end in `_uid` or `_uids`.
- Names that end in `Timestamp` end in `_time`, and are `datetime` objects instead of text.

| | Version 1 | Version 2 |
|---|---|---|
| Everything | `event["id"]` | `event.uid` |
| Events | `event["heading"]` | `event.heading` |
| | `event["startTimestamp"]`, `event["endTimestamp"]` | `event.start_time`, `event.end_time` |
| | `event["meetupTimestamp"]` | `event.meetup_time` |
| | `event["location"]["address"]` | `event.location.address` |
| | `event["responses"]["acceptedIds"]` | `event.responses.accepted_uids` |
| | `event["responses"]["waitinglistIds"]` | `event.responses.waiting_list_uids` |
| | `event["recipients"]["group"]["id"]` | `event.group_uid` |
| | `event["matchInfo"]["opponentName"]` | `event.match_info.opponent_name` |
| | `event["tasks"]["openTasks"]` | `event.tasks.open_tasks` |
| | `event["updated"]` (a number) | `event.updated` (a `datetime`) |
| Groups | `group["subGroups"]` | `group.subgroups` |
| | `group["fieldDefs"]` | `group.field_defs` |
| Members | `member["firstName"] + " " + member["lastName"]` | `member.full_name` |
| | `member["subGroups"]`, `member["roles"]` | `member.subgroup_uids`, `member.role_uids` |
| | `member["fields"]` | `member.custom_fields` |
| | `member["profile"]["id"]` | `member.profile.uid` |
| Posts | `post["timestamp"]` (text) | `post.timestamp` (a `datetime`) |
| | `post["groupId"]`, `post["ownerId"]` | `post.group_uid`, `post.owner_uid` |
| Polls | `post["poll"]["question"]`, `post["poll"]["dueBy"]` | `post.poll.question`, `post.poll.due` |
| | `option["votes"]` | `option.vote_uids` |
| Comments | `comment["fromProfileId"]` | `comment.from_profile_uid` |
| Chats | `chat["message"]["text"]` | `chat.message.text` |
| | `chat["message"]["msgNum"]`, `chat["message"]["user"]` | `chat.message.number`, `chat.message.user_uid` |
| | `chat["participants"]` | `chat.participant_uids` |
| Line-ups | `lineup["spondId"]`, `lineup["formationId"]` | `lineup.event_uid`, `lineup.formation_uid` |
| | `player["playerName"]`, `player["membershipId"]` | `player.name`, `player.member_uid` |
| Payments | `payment["paidAt"]`, `payment["paidByName"]` | `payment.paid_at`, `payment.paid_by_name` |

### Values that may be missing

In version 1, a key was missing if Spond had no value. In version 2, the attribute always exists, and is `None` or empty:

| Version 1 | Version 2 |
|---|---|
| `event.get("description")` | `event.description` |
| `event.get("location", {}).get("address")` | `event.location.address if event.location else None` |
| `if "location" in event:` | `if event.location is not None:` |
| `if event.get("cancelled"):` | `if event.cancelled:` |

Matches have their own type. Only a `Match` has `match_info`:

```python
from spond.event import Match

if isinstance(event, Match):
    print(event.match_info.opponent_name)
```

### Times

Times were text. Now they are `datetime` objects with a time zone, so you don't have to convert them yourself:

```python
# Version 1
start = datetime.fromisoformat(event["startTimestamp"])
day = event["startTimestamp"][:10]
```

```python
# Version 2
start = event.start_time
day = f"{event.start_time:%Y-%m-%d}"
```

The time zone is still UTC. Use `event.start_time.astimezone()` for the local time.

### If you need the dictionary

If you store the results as JSON, or pass them on to something else, you can turn any object back into a dictionary with Spond's names:

```python
data = event.model_dump(mode="json", exclude_unset=True)
text = event.model_dump_json(exclude_unset=True)
```

Dictionaries are only used where you look something up, such as `member.custom_fields[field_uid]`. [The README](https://github.com/Olen/Spond/blob/v2/README.md#dictionaries) has examples of all of them.

## 4. Call methods on the objects

Methods that change something, or belong to one event, are now on the object itself:

| Version 1 | Version 2 |
|---|---|
| `s.update_event(uid, {"heading": "New"})` | `event.update(heading="New")` |
| `s.invite_to_event(uid, member_ids)` | `event.invite(member_uids)` |
| `s.change_response(uid, member_id, {"accepted": "true"})` | `event.change_response(member_uid, accepted=True)` |
| `s.change_response(uid, member_id, {"accepted": "false", "declineMessage": "Sick"})` | `event.change_response(member_uid, accepted=False, decline_message="Sick")` |
| `s.get_event_attendance_xlsx(uid)` | `event.get_attendance_xlsx()` |
| `s.get_lineups(uid)` | `match.get_lineups()` |
| `s.create_post_comment(post_id, text)` | `post.add_comment(text)` |
| `s.update_member(group_id, member)` | `member.save()` |
| `s.get_members_xlsx(group_id)` | `group.get_members_xlsx()` |
| `s.send_message(text, user=user, group_uid=group_uid)` | `person.send_message(text)` |
| `s.send_message(text, chat_id=chat_id)` | `chat.send(text)` |

If you only have a `uid`, get the object first:

```python
event = await s.get_event(uid)
await event.update(heading="New heading")

person = await s.get_person("Kari Nordmann")
await person.send_message("Hi!")
```

Take care with these:

- **Existing tasks can't be changed.** Spond ignores it, also in version 1. Use `event.add_task()` to add new ones.
- **The methods update the object, and return nothing.** In version 1, they returned Spond's reply. The `get_...()` methods still return something, and `add_comment()` returns the new comment.
- **`None` clears a field.** In version 1, `update_event()` kept the current value if you used `None`. Leave the field out to keep it.
- **`update()` uses the new names**, so `{"startTimestamp": "..."}` becomes `start_time=...`, with a `datetime`.
- **`send_message()` uses the group where the person was found.** `get_person()` returns the first match in any group. To choose the group, find the member in `(await s.get_group(group_uid)).members`.
- **A changed member is saved with `save()`.** Change the attributes, not a dictionary:

```python
member.custom_fields[field_uid] = "XL"
await member.save()
```

## 5. Rename arguments

| Method | Version 1 | Version 2 |
|---|---|---|
| All | `group_id`, `subgroup_id` | `group_uid`, `subgroup_uid` |
| `get_posts()` | `prev_id` | `prev_uid` |
| `create_event()` | `member_ids` | `member_uids` |
| `create_event()` | `start`, `end` | `start_time`, `end_time` |
| `SpondClub.get_transactions()` | `club_id` | `club_uid` |

**The times in `get_events()` must have a time zone**, and the time of day is used. In version 1, only the date was used.

```python
from datetime import UTC, datetime

events = await s.get_events(min_start=datetime.now(UTC))
```

If you want everything from the start of today, as in version 1, use midnight:

```python
today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
events = await s.get_events(min_start=today)
```

## 6. Check how you handle errors

Code that catches `ValueError`, `KeyError` or `AuthenticationError` still works. The new types make it easier to tell them apart. They are also in version 1.3:

| Version 1 | Version 2 |
|---|---|
| `ValueError`, when a request fails | `SpondAPIError`, with `status` and `body` |
| `KeyError`, when nothing is found | `EventNotFoundError`, `GroupNotFoundError` or `PersonNotFoundError` |

There are also two new things to know about:

- `ChangesNotSavedError`: Spond accepted a request, but ignored some of the changes. Version 1 didn't notice.
- `UnexpectedValueWarning`: Spond sent a value of another type than expected. The field is left empty, and the rest works as usual.

## 7. Test it

- **Look for old code** by searching for `["`, `.get("` and `" in `.
- **Use a type checker**, such as [mypy](https://mypy-lang.org/). The library has type hints, so it finds most of what is left without running your code.
- **Run the parts that only read first.** Old code normally fails with a clear error, such as `'Event' object is not subscriptable`.
- **Use an event without invitations** to test changes. `create_event()` invites nobody unless you ask for it.

## From 1.2 or older

Version 1.3 also changed how some things work, and version 2 has the same changes. The most important ones are:

- **Failed requests raise an error.** In 1.2, some methods returned a dictionary with the error instead, or something that looked like a normal result.
- **`get_event()` always fetches the event from Spond**, and finds all events you have access to.
- **A failed login doesn't close the session.** `async with` takes care of it.
- **A refused login is not tried again by every call.** Call `login()` to try again.
- **`SpondClub.get_transactions()` returns only the payments from that call**, and not also those from earlier calls.

The [changelog](https://github.com/Olen/Spond/blob/v2/CHANGELOG.md) has the full list, under 1.3.0b1 and 1.3.0b2.

## Something missing?

Please [open an issue](https://github.com/Olen/Spond/issues) if something was hard to change, or is missing from this guide.
