# Spond
![spond logo](https://github.com/Olen/Spond/blob/main/images/spond-logo.png?raw=true)

Simple, unofficial library with some example scripts to access data from the [Spond](https://spond.com/) API.

> [!WARNING]
> **Version 2 breaks code written for version 1.** Groups, events and other results are objects instead of dictionaries, so `event["heading"]` is now `event.heading`.
>
> [The migration guide](https://github.com/Olen/Spond/blob/v2/MIGRATION.md) shows what to change. To stay on version 1, pin `spond<2` in your requirements, or install it with `pip install "spond<2"`.

**Contents:** [Install](#install) · [Getting started](#getting-started) · [Logging in](#logging-in) · [Groups and people](#groups-and-people) · [Events](#events) · [Posts and polls](#posts-and-polls) · [Messages](#messages) · [Spond Club](#spond-club) · [Saving changes](#saving-changes) · [Working with the objects](#working-with-the-objects) · [Errors and warnings](#errors-and-warnings) · [Example scripts](#example-scripts) · [Contributing](#contributing)

## Install

Version 2 is in beta. Install it with `pip install spond==2.0.0b2`.

`pip install spond` gives you version 1 until 2.0 is released.

### Requirements

- Python 3.11 or later
- `aiohttp` 3.14.4 or later
- `pydantic` 2.14 or later

## Getting started

You need the email address and password of a Spond account. The library can do what that account has access to.

```python
import asyncio
from datetime import UTC, datetime

from spond import spond


async def main() -> None:
    async with spond.Spond(username="me@example.invalid", password="secret") as s:
        for group in await s.get_groups():
            print(group.name, len(group.members))

        for event in await s.get_events(min_start=datetime.now(UTC)):
            print(event.start_time, event.heading, len(event.responses.accepted_uids))


asyncio.run(main())
```

- The library uses [asyncio](https://docs.python.org/3/library/asyncio.html). Write `async def` for functions that use it, and `await` when you call its methods. [This article](https://realpython.com/async-io-python/) is a good introduction.
- `async with` closes the connection at the end. If the client has to live longer than a block, call `await s.clientsession.close()` when you are done.
- `s` is the client in all the examples below.
- Everything in Spond has a `uid`, which you use to get it again.

## Logging in

The first request logs in for you. If the login is refused, you get an `AuthenticationError`. Later requests raise the same error without trying again, since too many attempts lock the account. Call `login()` to try again. A locked account raises `LoginAttemptsExceeded`.

### SMS codes

If your account uses SMS codes, the first request raises `TwoFactorRequired`. Submit the code with `login_2fa()`:

```python
from spond import TwoFactorRequired

try:
    groups = await s.get_groups()
except TwoFactorRequired as challenge:
    print(f"Code sent to {challenge.phone_number}")
    await s.login_2fa(input("SMS code: "))
    groups = await s.get_groups()
```

- You can also pass a function as `two_factor_code` when you create the client. It gets the `TwoFactorRequired` exception and returns the code.
- Use `resend_2fa()` to get a new SMS. If that doesn't help, create a new client to start over.
- To submit the code from another process, save `challenge.as_dict()` and pass it to `resume_challenge()`. See `examples/login_2fa.py`.

### Reusing a login

Save the tokens to avoid a new login, and a new SMS, each time your script runs:

```python
async with spond.Spond(
    username="me@example.invalid",
    password="secret",
    access_token=saved_access_token,
    refresh_token=saved_refresh_token,
) as s:
    await s.refresh_access_token()
```

After a login or a refresh, the tokens are in `s.token` and `s.refresh_token`. Store them as securely as your password.

A token is not renewed by itself. When it has expired, requests raise `SpondAPIError` with status 401. Call `refresh_access_token()`, or set `s.token = None` to log in with the password again.

## Groups and people

```python
groups = await s.get_groups()
group = await s.get_group(group_uid)

for member in group.members:
    print(member.full_name, member.email)
    for guardian in member.guardians:
        print("  guardian:", guardian.full_name, guardian.phone_number)
```

`get_group()` and `get_person()` use the groups that are already fetched. Call `get_groups()` to fetch them again.

### Finding a person

`get_person()` finds a member or guardian by `uid`, email address or full name, in any of your groups. The first match is returned.

```python
kari = await s.get_person("Kari Nordmann")
```

### Subgroups, roles and custom fields

Members have the `uid`s of their subgroups and roles. The values of custom fields are in `custom_fields`, and their names in `group.field_defs`:

```python
for subgroup in group.subgroups:
    members = [m for m in group.members if subgroup.uid in m.subgroup_uids]
    print(subgroup.name, len(members))

for field in group.field_defs:
    print(field.name, member.custom_fields.get(field.uid))
```

### Changing a member

```python
member.phone_number = "+4791234567"
await member.save()
```

See [Saving changes](#saving-changes). Guardians can't be changed with this library.

### The member list as Excel

```python
from pathlib import Path

Path("members.xlsx").write_bytes(await group.get_members_xlsx())
```

### Your own account

```python
profile = await s.get_profile()
print(profile.full_name, profile.primary_email)
```

## Events

### Getting events

```python
from datetime import UTC, datetime, timedelta

now = datetime.now(UTC)
events = await s.get_events(
    group_uid=group_uid, min_start=now, max_start=now + timedelta(days=30)
)
event = await s.get_event(events[0].uid)
```

All the arguments to `get_events()` are optional:

| Argument | |
|---|---|
| `group_uid`, `subgroup_uid` | Only events in this group or subgroup |
| `min_start`, `max_start` | Only events that start after or before this time. Spond counts from the meetup time, if there is one |
| `min_end`, `max_end` | Only events that end after or before this time |
| `include_scheduled` | Also events where the invitations are not sent yet |
| `include_hidden` | Also hidden events. Needs `group_uid` |
| `max_events` | How many to get. Defaults to 100 |

Times must have a time zone, such as `datetime.now(UTC)` or `datetime(2027, 1, 20, 18, 0, tzinfo=ZoneInfo("Europe/Oslo"))`.

### What an event has

| Attributes | |
|---|---|
| `heading`, `description`, `location` | What and where |
| `start_time`, `end_time`, `open_ended` | When |
| `meetup_prior`, `meetup_time` | Minutes from meeting to start, and when to meet |
| `responses` | Who is invited, and what they have answered |
| `max_accepted`, `rsvp_date` | How many can come, and the deadline for answering |
| `owners`, `comments`, `attachments`, `tasks` | Hosts, comments, files and tasks |
| `recipients` | The group and all its members, also those who are not invited |
| `group_uid`, `url` | The group it belongs to, and its address in the web client |
| `cancelled`, `cancelled_reason` | |

`location` is `None` if the event has none.

### Who is coming

`event.responses` has the `uid`s of the members, by what they have answered: `accepted_uids`, `declined_uids`, `unanswered_uids`, `waiting_list_uids` and `unconfirmed_uids`. `all_uids` has everyone who is invited.

```python
group = await s.get_group(event.group_uid)
for member in group.members:
    if member.uid in event.responses.accepted_uids:
        print(member.full_name)
```

The lists can also have people who are not in the group, for example because they have left it. `get_person(uid)` raises `PersonNotFoundError` for them.

### Creating an event

```python
from datetime import datetime
from zoneinfo import ZoneInfo

oslo = ZoneInfo("Europe/Oslo")
event = await s.create_event(
    group_uid,
    "Training",
    start_time=datetime(2027, 1, 20, 18, 0, tzinfo=oslo),
    end_time=datetime(2027, 1, 20, 19, 30, tzinfo=oslo),
    description="Bring water",
)
```

**Nobody is invited unless you ask for it.** Use `member_uids=[...]` to invite some members, or `invite_all=True` to invite the whole group. Invitations are sent immediately.

### Changing an event

```python
from spond.event import Location

event.heading = "Training outdoors"
event.start_time += timedelta(hours=1)
event.location = Location(feature="Stadium", address="Street 1")
await event.save()

await event.update(description="", rsvp_date=None)
```

See [Saving changes](#saving-changes).

### Inviting, answering and cancelling

```python
await event.invite([kari.uid])
await event.invite(invite_all=True)

await event.change_response(kari.uid, accepted=True)
await event.change_response(kari.uid, accepted=False, decline_message="Sick")

await event.cancel()
await event.cancel(notify=True, reason="Too much snow")
```

- Invitations are sent immediately. Those who are already invited stay invited.
- Members with `respondent` set to `False` can't be invited. Spond doesn't say so, but they will be missing from `event.responses`.
- `cancel()` tells nobody unless you use `notify=True`. A cancelled event still exists, but can't be changed.

### Tasks

```python
for task in event.tasks.open_tasks:
    print(task.name, "still needed:", task.remaining)

await event.add_task("Bring a cake", limit=2)
```

`open_tasks` can be taken by anyone, and `assigned_tasks` are given to someone. Tasks can only be changed or removed in the Spond app.

### Attendance as Excel

```python
Path("attendance.xlsx").write_bytes(await event.get_attendance_xlsx())
```

This is the same file as in the web client. See `examples/attendance.py` for how to make your own.

### Matches

Events that are matches are a `Match`, which has everything an `Event` has, and also `match_info` and `get_lineups()`:

```python
from spond.event import Match

if isinstance(event, Match):
    info = event.match_info
    print(info.team_name, info.team_score, "-", info.opponent_score, info.opponent_name)

    formations = {f.uid: f.name for f in await s.get_formations()}
    for lineup in await event.get_lineups():
        print(lineup.name, formations.get(lineup.formation_uid))
        for player in lineup.players:
            print(player.name, player.x, player.y)
```

- The score can only be set in the Spond app.
- If you change the name of a team, Spond also replaces the heading.
- Only the event's hosts and the group's administrators can see the line-ups.

## Posts and polls

```python
posts = await s.get_posts(group_uid=group_uid, max_posts=20)
polls = await s.get_posts(group_uid=group_uid, polls=True)

for post in posts:
    print(post.timestamp, post.title, len(post.comments))
```

Posts are returned with the newest first. To get older ones, start from the last one you have:

```python
last = posts[-1]
older = await s.get_posts(max_timestamp=last.timestamp, prev_uid=last.uid)
```

Create, change, comment on and delete them like this. The members are notified about new posts and polls, as in the app.

```python
post = await s.create_post(group_uid, "New shirts", "They have arrived!")
await post.update(title="New shirts have arrived")
await post.add_comment("Pick them up at training")
await post.delete()

poll = await s.create_poll(
    group_uid,
    "Which day is best?",
    ["Monday", "Thursday"],
    due=datetime(2027, 1, 20, 12, 0, tzinfo=oslo),
    multiple_choice=True,
)
```

Deleting can't be undone.

The question and answers of a poll are in `poll`:

```python
for post in polls:
    print(post.poll.question)
    for option in post.poll.options:
        print("  ", option.text, len(option.vote_uids))
```

## Messages

```python
await kari.send_message("See you at training!")

for chat in await s.get_messages():
    if chat.unread and chat.message is not None:
        print(chat.name, chat.message.text)
        await chat.send("Thanks!")
```

- You can send messages to members and guardians who have a Spond account, that is, when `profile` is not `None`.
- Only the latest message in each chat is available.

## Spond Club

Payments in Spond Club have their own client. SMS codes are not supported.

```python
from spond.club import SpondClub

async with SpondClub(username="me@example.invalid", password="secret") as sc:
    for payment in await sc.get_transactions(club_uid, max_items=50):
        print(payment.paid_at, payment.payment_name, payment.paid_by_name)
```

You find `club_uid` in the address of the Spond Club web page. It is not the same as `group_uid`.

## Saving changes

Events, posts and members have `save()` and `update()`:

```python
event.heading = "New heading"
event.description = "Bring water"
await event.save()

await event.update(heading="New heading", description="Bring water")
```

- `save()` sends all your changes in one request. `update()` sets the fields and saves them in one line.
- If you call `save()` or `event.invite()` several times at once on the same object, they run one after the other.
- Only the fields you have changed are sent. If others have changed other fields in the meantime, their changes are kept, and the object is updated with them.
- `None` or an empty value clears a field.
- Fields that can't be changed raise an error when you set them, for example `event.responses`.
- `save()` compares with what the object had when it was fetched. If that is a while ago, call `await event.refresh()` first. It also drops changes you have not saved.
- If Spond refuses, you get a `SpondAPIError`. Your changes are still on the object, so you can correct them and call `save()` again.
- Sometimes Spond answers that all is well, but ignores a change. This raises `ChangesNotSavedError`, with the names in `fields`.

## Working with the objects

- **Attributes always exist.** If Spond has no value, they are `None` or empty.
- **Times** are `datetime` objects with a time zone. Use `event.start_time.astimezone()` to get the local time.
- **Comparing:** `event_a == event_b` compares the contents. Use `event_a.uid == event_b.uid` to see whether they are the same event.
- **Looking up:** `{event.uid: event for event in events}` makes it quick to find an event.
- **Dictionaries and JSON:** `event.model_dump(mode="json", exclude_unset=True)` returns a dictionary with the names Spond uses, and `event.model_dump_json(exclude_unset=True)` returns it as text. Without `exclude_unset`, they also have the fields that are empty.
- **Dictionaries** are only used where you [look something up](#dictionaries), such as the custom fields of a member.
- **Fields that this library doesn't know** are kept, under the name Spond uses.
- **Printing** an object only shows a few details, so that personal details don't end up in logs by accident.

All the attributes are in the API documentation. The [published version](https://olen.github.io/Spond/) is for version 1 until 2.0 is released. To see it for version 2, run `uv run pdoc --docformat numpy spond` in a copy of this repository.

### Dictionaries

These are the only dictionaries in the results. Use `.get()`, since there is only an entry when there is something to find.

| Dictionary | Look up | To get |
|---|---|---|
| `member.custom_fields` | `uid` of a field in `group.field_defs` | The value for this member |
| `event.responses.decline_messages` | `uid` of a member | The reason for declining |
| `event.responses.registered_attendance` | `uid` of a member | `"ATTENDED"` or `"ABSENT"` |
| `reactions` on posts, comments and chat messages | An emoji | Who used it, and when |

The shirt size of everyone in a group, from a custom field called "Shirt size":

```python
for field in group.field_defs:
    if field.name == "Shirt size":
        for member in group.members:
            print(member.full_name, member.custom_fields.get(field.uid, "not filled in"))
```

Why people have declined an event:

```python
group = await s.get_group(event.group_uid)
for member in group.members:
    reason = event.responses.decline_messages.get(member.uid)
    if reason is not None:
        print(member.full_name, reason.message)
```

Who came, if the hosts have registered it:

```python
group = await s.get_group(event.group_uid)
for member in group.members:
    if event.responses.registered_attendance.get(member.uid) == "ATTENDED":
        print(member.full_name)
```

How many have used each emoji on a post:

```python
for emoji, people in post.reactions.items():
    print(emoji, len(people))
```

`people` is also a dictionary, with the `uid` of each person's account, and the time they reacted.

## Errors and warnings

```python
from spond import EventNotFoundError, SpondAPIError

try:
    event = await s.get_event(uid)
except EventNotFoundError:
    print("There is no such event")
except SpondAPIError as e:
    print("Spond refused the request:", e.status, e.body)
```

| Error | |
|---|---|
| `SpondError` | All the errors below |
| `SpondAPIError` | The request failed. Has `status` and `body` |
| `EventNotFoundError`, `GroupNotFoundError`, `PersonNotFoundError` | Nothing was found. They are all a `SpondNotFoundError` |
| `ChangesNotSavedError` | Spond ignored some of the changes in a `save()`. Has `fields` |
| `AuthenticationError` | The login failed |
| `TwoFactorRequired`, `LoginAttemptsExceeded` | An SMS code is needed, or the account is locked. Both are an `AuthenticationError` |

Import them from `spond`. Wrong arguments raise `ValueError`, and connection problems raise the errors from `aiohttp`.

### Unexpected values

Spond has no public documentation of its API, so the types are based on what we have seen. If Spond sends a value of another type, that field is left empty, and you get an `UnexpectedValueWarning` with its name. The rest works as usual, but the field can't be saved, since that could delete the value at Spond.

Please [open an issue](https://github.com/Olen/Spond/issues) if you see one. The warning doesn't show the contents.

## Example scripts

The following scripts are included in `examples/`.  Some of the scripts might require additional packages to be installed (such as `ics` for `ical.py`).

Rename the file `config.py.sample` to `config.py` and add your username and password to the file before running the samples.

### ical.py
Generates an ics-file of upcoming events.

### groups.py
Generates a json-file for each group you are a member of.

### lineups.py
Prints a text pitch diagram of the line-up for each match event that has one, using the players' normalised coordinates.

### attendance.py &lt;-f from_date&gt; &lt;-t to_date&gt; [-a]
Generates a csv-file for each event from `from_date` up to, but not including, `to_date`, with attendance status of all organizers.  The optional parameter `-a` also includes all members that has been invited.

### transactions.py
Generates a csv-file for transactions / payments appeared in [Spond Club](https://www.spond.com/spond-club-overview/) > Finance > Payments.

### update_member.py
Changes the value of a custom field for one member of a group. Set `group_id` in `config.py` first.

### manual_test_functions.py
Demonstrates most `get...()` methods.

### login_2fa.py
Starts an SMS challenge, then verifies the code on a new client (the two-process flow). Accounts without SMS two-factor authentication log in on the first step.

## API documentation

The library's API documentation is generated from the docstrings in `src/spond`
using [pdoc](https://pdoc.dev/) and published to GitHub Pages on every push
to `main`:

**[https://olen.github.io/Spond/](https://olen.github.io/Spond/)**

To browse docs locally (useful when iterating on docstrings),
start the pdoc dev server:

```shell
uv run pdoc --docformat numpy spond
```

A browser tab opens at `http://localhost:8080` with a searchable, navigable
view of all public modules, classes, and methods, and a "View Source" link
next to each one. Pages update automatically when the docstrings change.

To generate static HTML instead:

```shell
uv run pdoc --docformat numpy -o docs/ spond
```

The `--docformat numpy` flag parses NumPy-style `Parameters`, `Returns`, and
`Raises` sections as structured lists — omit it and the param list renders as
one flat paragraph.

## Contributing

The project uses [ruff](https://docs.astral.sh/ruff/) for formatting and linting.
Contributors should run checks on contributed code: 

```shell
uv run ruff format
uv run ruff check
uv run ruff check --fix  # autofix where possible
uv run mypy .
```
These checks are enforced on PRs.

### Branches and releases

- `main` has the current version. Most PRs should go there.
- Branches named after a major version, such as `v2`, are for versions that are developed or maintained next to `main`.

A new version is released when `version` in `pyproject.toml` is changed on one of these branches. `CHANGELOG.md` must have a section for it, which is used as the release notes. Versions such as `1.3.0b1` are published as pre-releases, which `pip` only installs when asked to: `pip install --pre spond`.

### Keeping a PR up to date with `main`

Add the `updateme` label to a PR targeting `main` and a GitHub Actions workflow will automatically merge `main` into the PR branch every time `main` advances. This is opt-in: PRs without the label are left alone.

Limitations:
- Only acts on PRs whose base branch is `main`. PRs targeting other branches are ignored even with the label.
- Only works for PRs from branches in this repository. PRs from forks cannot be pushed to via the workflow's token and will be skipped (the workflow logs which PRs it skipped).
- If `gh pr update-branch` fails for a given PR (merge conflict, branch protection rule, transient API error, etc.), that PR is skipped for this run and the failure is logged. The label stays on, so the next push to `main` will retry automatically.
