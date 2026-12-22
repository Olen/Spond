"""Log in when the account uses SMS two-factor authentication.

`start_login` is the password step. With SMS two-factor authentication it
returns `TwoFactorRequired.as_dict()`, which is JSON-serialisable. Without
it, login finishes and the return value is None.

`verify_in_new_client` is the second step, which can run in another process:
create a client, restore the challenge with `resume_challenge` and submit the
code with `login_2fa`.

Rename config.py.sample to config.py and set the username and password
before running.
"""

import asyncio
import json

from config import password, username

from spond import TwoFactorRequired, spond


async def start_login() -> dict[str, str] | None:
    """Password step. Return a saved challenge, or None when login completed."""
    s = spond.Spond(username=username, password=password)
    try:
        await s.login()
    except TwoFactorRequired as challenge:
        return challenge.as_dict()
    else:
        print("Logged in without an SMS challenge.")
        return None
    finally:
        await s.clientsession.close()


async def verify_in_new_client(saved: dict[str, str]) -> None:
    """Verify an SMS code for a challenge started in another process."""
    s = spond.Spond(username=username, password=password)
    try:
        s.resume_challenge(**saved)
        code = input(f"SMS code ({saved['channel']} to {saved['phone_number']}): ")
        await s.login_2fa(code)
        groups = await s.get_groups()
        for group in groups:
            print(group["name"])
    finally:
        await s.clientsession.close()


async def main() -> None:
    saved = await start_login()
    if saved is None:
        return
    # Store this as securely as a password if you pass it to another process.
    challenge_json = json.dumps(saved)
    await verify_in_new_client(json.loads(challenge_json))


asyncio.run(main())
