# Spond
![spond logo](https://github.com/Olen/Spond/blob/main/images/spond-logo.png?raw=true)

Simple, unofficial library with some example scripts to access data from the [Spond](https://spond.com/) API.

## Install

`pip install spond`

### Requirements

- Python 3.11 or later
- `aiohttp` 3.14.4 or later

## Usage

You need a username and password from Spond

### Example code

```
import asyncio
from spond import spond

username = 'my@mail.invalid'
password = 'Pa55worD'
group_id = 'C9DC791FFE63D7914D6952BE10D97B46'  # fake 

async def main():
    s = spond.Spond(username=username, password=password)
    group = await s.get_group(group_id)
    print(group['name'])
    await s.clientsession.close()

asyncio.run(main())

```

### SMS two-factor authentication

Spond's second factor is an SMS code, not an authenticator-app (TOTP) code.
Accounts without it are unchanged: the password login returns an access token.
Accounts with it answer `POST auth2/login` with a challenge instead of an
`accessToken`:

```json
{"token": "<challenge>", "phoneNumber": "<number>", "channel": "sms"}
```

`login()` raises `TwoFactorRequired` and leaves the HTTP session open. Submit
the code with `login_2fa()`; that posts `{"token", "code", "phoneNumber"}` to
`auth2/2fa/verify` and then continues as a normal login. Catch
`TwoFactorRequired` before `AuthenticationError` — it is a subclass.

Do not call `login()` again to get another code. Spond starts a new challenge
and sends a new SMS on every password login, and enough attempts lock the
account (`errorKey` `outOfLoginAttempts`, code 1002), raised as
`LoginAttemptsExceeded`. Ask for another SMS with `resend_2fa()`, which posts
the current challenge token to `auth2/2fa/resend`.

```python
import asyncio

from spond import LoginAttemptsExceeded, TwoFactorRequired, spond

async def main():
    s = spond.Spond(username="me@example.invalid", password="secret")
    try:
        try:
            groups = await s.get_groups()
        except TwoFactorRequired as challenge:
            print(f"Code sent by {challenge.channel} to {challenge.phone_number}")
            await s.login_2fa(input("SMS code: "))
            groups = await s.get_groups()
        print(groups)
    except LoginAttemptsExceeded:
        print("Account is locked; wait before trying again.")
    finally:
        await s.clientsession.close()

asyncio.run(main())
```

To supply the code without catching the exception, pass `two_factor_code`.
It is called with the `TwoFactorRequired` instance and may be a coroutine:

```python
async def prompt(challenge):
    print(f"Code sent to {challenge.phone_number}")
    return input("SMS code: ")

s = spond.Spond(username=username, password=password, two_factor_code=prompt)
```

A successful login stores `s.token` and, when Spond returns one,
`s.refresh_token`. Pass them back in later to skip both the password login
and the SMS. `refresh_access_token()` posts `{"value": <refresh token>}` to
`auth2/login/refresh` and does not fall back to the password login.

```python
s = spond.Spond(
    username="me@example.invalid",
    password="secret",
    access_token=saved_access_token,
    refresh_token=saved_refresh_token,
)
await s.refresh_access_token()
```

The challenge can be finished in another process. `TwoFactorRequired.as_dict()`
is JSON-serialisable (`token`, `phone_number`, `channel`). Restoring it does
not post the password and does not send another SMS:

```python
import json

from spond import TwoFactorRequired, spond

async def start():
    s = spond.Spond(username="me@example.invalid", password="secret")
    try:
        await s.login()
    except TwoFactorRequired as challenge:
        return json.dumps(challenge.as_dict())
    finally:
        await s.clientsession.close()

async def finish(saved_json, code):
    restored = json.loads(saved_json)
    s = spond.Spond(username="me@example.invalid", password="secret")
    try:
        s.resume_challenge(**restored)
        await s.login_2fa(code)
    finally:
        await s.clientsession.close()
```

The same fields can be passed to the constructor instead of `resume_challenge`:

```python
s = spond.Spond(
    username="me@example.invalid",
    password="secret",
    challenge_token=restored["token"],
    challenge_phone=restored["phone_number"],
    challenge_channel=restored["channel"],
)
await s.login_2fa(code)
```

See `examples/login_2fa.py`.

SMS two-factor authentication is supported by `Spond`, but not by `SpondClub`.

## Key methods

### get_groups()

Get details of all your group memberships and all members of those groups.

### get_events([group_id, subgroup_id, include_scheduled, max_end, min_end, max_start, min_start, max_events])

Get details of events, limited to 100 by default.
Optional parameters allow filtering by start and end datetimes, group and subgroup; more events to be returned; inclusion of 'scheduled' events.

### get_person()
Get a member's details.

### get_messages(max_chats=100)
Get chats, limited to 100 by default.
Optional parameter allows more events to be returned.

### send_message(text, user=None, group_uid=None, chat_id=None)
Send a message with content `text`.
Either specify an existing `chat_id`, or both `user` and `group_uid` for a new chat.

### get_event_attendance_xlsx()
Get Excel attendance report for a single event, available via the web client.

### get_lineups(uid)
Get the line-ups set for a match event, including each player's normalised pitch coordinates and the substitutes.
Line-ups are created in the Spond mobile app and are not rendered by the web client.
They carry `HOSTS_AND_ADMINS_ONLY` visibility, so they are readable only by an event's hosts and admins.

### get_formations()
Get Spond's catalogue of formation templates, used to resolve the `formationId` from `get_lineups()` to a name such as `4-4-2`.

### change_response()
Change a member's response for an event (e.g. accept/decline)

### get_posts([group_id, max_posts, include_comments, max_timestamp, prev_id])
Retrieve posts from group walls, newest first.
Use `max_timestamp` to get posts from a given time and earlier. To get the next page, use the `timestamp` of the last post you have, and its `id` as `prev_id`.

### create_post(group_id, title, body, comments_disabled=False)
Publish a post on a group wall. Members are notified as for any other post.

### create_poll(group_id, question, options, due, description="", multiple_choice=False, hide_votes=False, comments_disabled=False)
Publish a poll on a group wall. `options` is a list of answers, and `due` must be a timezone-aware datetime.
Members are notified as for any other poll.

### create_post_comment(post_id, text)
Add a comment to a post.

### create_event(group_id, heading, start, end=None, description="", member_ids=None, invite_all=False, comments_disabled=False)
Create an event. `start` and `end` must be timezone-aware datetimes.
Nobody is invited by default. Use `member_ids` to invite specific members, or `invite_all=True` to invite the whole group.
Invitations are sent immediately.

### invite_to_event(uid, member_ids=None, invite_all=False)
Invite members to an existing event, for example one created without invitations.
Use either `member_ids` or `invite_all=True`. Members who are already invited stay invited.

### get_profile()
Retrieve information connected to the user's account.

### update_member()
Change details about a member. First use get_groups() to get all the member details,
find the member you want to change and make the changes, then use this method to
update in Spond.

### get_members_xlsx()
Get the Excel member export that is downloadable from the Spond web page.

## Example scripts

The following scripts are included in `examples/`.  Some of the scripts might require additional packages to be installed (csv, ical etc).

Rename the file `config.py.sample` to `config.py` and add your username and password to the file before running the samples.

### ical.py
Generates an ics-file of upcoming events.

### groups.py
Generates a json-file for each group you are a member of.

### lineups.py
Prints a text pitch diagram of the line-up for each match event that has one, using the players' normalised coordinates.

### attendance.py &lt;-f from_date&gt; &lt;-t to_date&gt; [-a]
Generates a csv-file for each event between `from_date` and `to_date` with attendance status of all organizers.  The optional parameter `-a` also includes all members that has been invited.

### transactions.py
Generates a csv-file for transactions / payments appeared in [Spond Club](https://www.spond.com/spond-club-overview/) > Finance > Payments.

### update_member.py
Changes the value of a custom field for one member of a group. Set `group_id` in `config.py` first.

### manual_test_functions.py
Demonstrates most `get...()` methods.

### login_2fa.py
Starts an SMS challenge, then verifies the code on a new client (the two-process flow). Accounts without SMS two-factor authentication log in on the first step.

## AsyncIO
[Asyncio](https://docs.python.org/3/library/asyncio.html) might seem intimidating in the beginning, but for basic stuff, it is quite easy to follow the examples above, and just remeber to prefix functions that use the API with `async def ...` and to `await` all API-calls and all calls to said functions.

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
