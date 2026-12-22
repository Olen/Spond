# Spond
![spond logo](https://github.com/Olen/Spond/blob/main/images/spond-logo.png?raw=true)

Simple, unofficial library with some example scripts to access data from the [Spond](https://spond.com/) API.

> [!WARNING]
> **Version 2 breaks code written for version 1.** Groups, events and other results are objects instead of dictionaries, so `event["heading"]` is now `event.heading`.
>
> To stay on version 1, pin `spond<2` in your requirements, or install it with `pip install "spond<2"`.

## Install

`pip install spond`

### Requirements

- Python 3.11 or later
- `aiohttp` 3.14.4 or later
- `pydantic` 2.14 or later

## Usage

You need a username and password from Spond

### Example code

```
import asyncio
from spond import spond

username = 'my@mail.invalid'
password = 'Pa55worD'
group_uid = 'C9DC791FFE63D7914D6952BE10D97B46'  # fake 

async def main():
    async with spond.Spond(username=username, password=password) as s:
        group = await s.get_group(group_uid)
        print(group.name)

asyncio.run(main())

```

### Results

The `get_...()` methods return objects, such as `Group`, `Member`, `Event` and `Post`:

```python
for event in await s.get_events():
    print(event.start_time, event.heading, len(event.responses.accepted_uids))
```

- The API documentation lists the attributes of each type. The [published version](https://olen.github.io/Spond/) is for version 1 until 2.0 is released, so run `uv run pdoc --docformat numpy spond` in a copy of this repository to see it.
- Times are timezone-aware `datetime` objects.
- `event_a == event_b` compares the contents. Use `event_a.uid == event_b.uid` to see whether they are the same event.
- `event.model_dump(mode="json", exclude_unset=True)` returns a dictionary with the names Spond uses. Without `exclude_unset`, it also has the fields that are empty.
- A few less used values are dictionaries with Spond's own names, for example `event.recipients` and `post.poll`.

### SMS two-factor authentication

If your account uses SMS codes, the first call raises `TwoFactorRequired`. Submit the code with `login_2fa()`:

```python
import asyncio

from spond import TwoFactorRequired, spond

async def main():
    async with spond.Spond(username="me@example.invalid", password="secret") as s:
        try:
            groups = await s.get_groups()
        except TwoFactorRequired as challenge:
            print(f"Code sent to {challenge.phone_number}")
            await s.login_2fa(input("SMS code: "))
            groups = await s.get_groups()
        for group in groups:
            print(group.name)

asyncio.run(main())
```

- You can also pass a function as `two_factor_code`. It gets the `TwoFactorRequired` exception and returns the code.
- Use `resend_2fa()` to get a new SMS.
- If the code has expired and a new SMS doesn't help, create a new client to start over.
- Too many logins lock the account. This raises `LoginAttemptsExceeded`.
- To submit the code from another process, save `challenge.as_dict()` and pass it to `resume_challenge()`. See `examples/login_2fa.py`.

`SpondClub` does not support SMS codes.

### Reusing a login

Save the tokens to avoid a new login, and a new SMS, each time your script runs:

```python
s = spond.Spond(
    username="me@example.invalid",
    password="secret",
    access_token=saved_access_token,
    refresh_token=saved_refresh_token,
)
await s.refresh_access_token()
```

After a login or a refresh, the tokens are in `s.token` and `s.refresh_token`. Store them as securely as your password.

A token is not renewed by itself. When it has expired, requests raise `SpondAPIError` with status 401. Call `refresh_access_token()`, or set `s.token = None` to log in with the password again.

### Errors

These errors are all a `SpondError`, and can be imported from `spond`:

- `SpondAPIError`: the request failed. The HTTP status is in `status`, and the answer from Spond in `body`.
- `EventNotFoundError`, `GroupNotFoundError` and `PersonNotFoundError`: nothing was found. They are all a `SpondNotFoundError`.
- `ChangesNotSavedError`: Spond ignored some of the changes in a `save()`.
- `AuthenticationError`: the login failed.

If Spond sends a value of another type than expected, the field is left empty, and you get an `UnexpectedValueWarning` with the name of the field. The rest works as usual, but that field can't be saved, since that could delete the value at Spond. Please [open an issue](https://github.com/Olen/Spond/issues) if you see one.

Wrong arguments raise `ValueError`, and connection problems raise the errors from `aiohttp`.

## Making changes

```python
event = await s.get_event(uid)

event.heading = "New heading"
event.location.address = "Street 1"
await event.save()

await event.update(description="Bring water", rsvp_date=None)
```

- `save()` sends all your changes in one request. `update()` sets the fields and saves them in one line.
- Only the fields you have changed are sent. If others have changed other fields in the meantime, their changes are kept, and the object is updated with them.
- `None` or an empty value clears a field.
- `save()` compares with what the object had when it was fetched. If that is a while ago, call `refresh()` on an event first.
- If Spond refuses, you get a `SpondAPIError`. Your changes are still on the object, so you can correct them and call `save()` again.
- Sometimes Spond answers that all is well, but ignores a change. This raises `ChangesNotSavedError`, with the names in `fields`.
- `refresh()` fetches the event again, and drops changes you have not saved.

`save()` and `update()` work the same way for events, posts and members.

### Events

- `invite(member_uids)` or `invite(invite_all=True)`: invite members. Invitations are sent immediately, and those who are already invited stay invited.
- `change_response(member_uid, accepted, decline_message="")`: accept or decline for a member.
- `cancel(notify=False, reason="")`: cancel the event. Nobody is told unless you use `notify=True`.
- `get_attendance_xlsx()`: Spond's Excel report of the attendance.
- `get_lineups()`: only for matches. Only the event's hosts and the group's administrators can see the line-ups.

Matches are a `Match`, which is also an `Event`:

```python
from spond.event import Match

if isinstance(event, Match):
    print(event.match_info.opponent_name, await event.get_lineups())
```

### Posts and polls

- `add_comment(text)`: write a comment.
- `delete()`: delete the post. This can't be undone.

### People, groups and chats

- `member.send_message(text)` and `guardian.send_message(text)`: send a message to one person. They need to have a Spond account.
- `chat.send(text)`: send a message in a chat from `get_messages()`.
- `group.get_members_xlsx()`: Spond's Excel file with all the members.

```python
kari = await s.get_person("Kari Nordmann")  # A member. Guardians can't be changed.
await kari.update(phone_number="+4791234567")
await kari.send_message("I have updated your phone number")
```

## Key methods

### get_groups()

Get details of all your group memberships and all members of those groups.

### get_group(uid)
Get one group.

### get_event(uid)
Get one event.

### get_events([group_uid, subgroup_uid, include_scheduled, include_hidden, max_end, min_end, max_start, min_start, max_events])

Get details of events, limited to 100 by default.
Optional parameters allow filtering by start and end times (timezone-aware `datetime`s), group and subgroup; more events to be returned; inclusion of 'scheduled' events.

### get_person(user)
Find a member or guardian by name, email or `uid`.

### get_messages(max_chats=100)
Get chats, limited to 100 by default.
Optional parameter allows more chats to be returned.

### get_formations()
Get Spond's catalogue of formation templates, used to resolve the `formation_uid` of a line-up to a name such as `4-4-2`.

### get_posts([group_uid, max_posts, include_comments, max_timestamp, prev_uid, polls])
Retrieve posts from group walls, newest first. Use `polls=True` to get polls instead.
Use `max_timestamp` to get posts from a given time and earlier. To get the next page, use the `timestamp` of the last post you have, and its `uid` as `prev_uid`.

### create_post(group_uid, title, body, comments_disabled=False)
Publish a post on a group wall. Members are notified as for any other post.

### create_poll(group_uid, question, options, due, description="", multiple_choice=False, hide_votes=False, comments_disabled=False)
Publish a poll on a group wall. `options` is a list of answers, and `due` must be a timezone-aware datetime.
Members are notified as for any other poll.

### create_event(group_uid, heading, start_time, end_time=None, description="", member_uids=None, invite_all=False, comments_disabled=False)
Create an event. `start_time` and `end_time` must be timezone-aware datetimes.
Nobody is invited by default. Use `member_uids` to invite specific members, or `invite_all=True` to invite the whole group.
Invitations are sent immediately.

### get_profile()
Retrieve information connected to the user's account.

### SpondClub.get_transactions(club_uid, skip=None, max_items=100)
Get payments from Spond Club. This has its own client, `spond.club.SpondClub`. See `examples/transactions.py`.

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

## AsyncIO
If [asyncio](https://docs.python.org/3/library/asyncio.html) is new to you, follow the examples above. Write `async def` for functions that use the library, and `await` when you call them.

[This article](https://realpython.com/async-io-python/) will give a nice introduction to both why, when and how to use asyncio in projects.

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
