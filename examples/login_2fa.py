"""Log in when the account uses SMS two-factor authentication.

`start_login` is the password step. With SMS two-factor authentication it
returns `TwoFactorRequired.as_dict()`, which is JSON-serialisable. Without
it, login finishes and the return value is None.

`verify_in_new_client` is the second step, including in another process:
construct a client with the saved challenge (or call `resume_challenge`)
and `login_2fa`. That does not post the password again and does not send
a new SMS.

Do not call login() a second time to obtain a new code. Use resend_2fa()
for another SMS against the same challenge. Too many password logins raise
LoginAttemptsExceeded (errorKey outOfLoginAttempts, code 1002).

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
    s = spond.Spond(
        username=username,
        password=password,
        challenge_token=saved["token"],
        challenge_phone=saved["phone_number"],
        challenge_channel=saved.get("channel", "sms"),
    )
    try:
        # Equivalent: s.resume_challenge(**saved)
        code = input(f"SMS code ({saved['channel']} to {saved['phone_number']}): ")
        await s.login_2fa(code)
        groups = await s.get_groups()
        for group in groups or []:
            print(group["name"])
    finally:
        await s.clientsession.close()


async def main() -> None:
    saved = await start_login()
    if saved is None:
        return
    print("Pass this JSON to the process that submits the SMS code:")
    print(json.dumps(saved))
    await verify_in_new_client(saved)


asyncio.run(main())
