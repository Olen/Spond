"""Use Spond 'get' functions to summarise available data.

Intended as a simple end-to-end test for assurance when making changes, where there are
gaps in test suite coverage.

Doesn't yet use `get_person(user)` or any `send_`, `update_` methods.
"""

import asyncio
import tempfile

from config import club_id, password, username
from spond import club, spond, JSONDict

DUMMY_ID = "DUMMY_ID"

MAX_EVENTS = 10
MAX_CHATS = 10
MAX_POSTS = 10
MAX_TRANSACTIONS = 10


async def main() -> None:

    # SPOND
    async with spond.Spond(username=username, password=password) as s:
        # Profile
        print("\nGetting profile...")
        profile = await s.get_profile()
        print(_profile_summary(profile))

        # Groups
        print("\nGetting all groups...")
        groups = await s.get_groups()
        print(f"{len(groups)} groups:")
        for i, group in enumerate(groups):
            print(f"[{i}] {_group_summary(group)}")

        # Events
        print(f"\nGetting up to {MAX_EVENTS} events...")
        events = await s.get_events(max_events=MAX_EVENTS)
        print(f"{len(events)} events:")
        for i, event in enumerate(events):
            print(f"[{i}] {_event_summary(event)}")

        # Chats (messages)
        print(f"\nGetting up to {MAX_CHATS} chats...")
        chats = await s.get_messages(max_chats=MAX_CHATS)
        print(f"{len(chats)} chats:")
        for i, chat in enumerate(chats):
            print(f"[{i}] {_chat_summary(chat)}")

        # Posts
        print(f"\nGetting up to {MAX_POSTS} posts...")
        posts = await s.get_posts(max_posts=MAX_POSTS)
        print(f"{len(posts)} posts:")
        for i, post in enumerate(posts):
            print(f"[{i}] {_post_summary(post)}")

        # Single-event fetch (uses the singular `sponds/{uid}` endpoint)
        print("\nGetting the first event by id...")
        e = events[0]
        event = await s.get_event(e["id"])
        print(_event_summary(event))

        # Attendance export
        print("\nGetting attendance report for the first event...")
        data = await s.get_event_attendance_xlsx(e["id"])
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".xlsx",
            delete=False,
        ) as temp_file:
            temp_file.write(data)
            print(f"Check out {temp_file.name}")

    # SPOND CLUB
    async with club.SpondClub(username=username, password=password) as sc:
        print(f"\nGetting up to {MAX_TRANSACTIONS} transactions...")

        # Transactions
        transactions = await sc.get_transactions(
            club_id=club_id,
            max_items=MAX_TRANSACTIONS,
        )
        print(f"{len(transactions)} transactions:")
        for i, t in enumerate(transactions):
            print(f"[{i}] {_transaction_summary(t)}")


def _profile_summary(profile: JSONDict) -> str:
    return (
        f"id='{profile['id']}', "
        f"firstName='{profile['firstName']}, "
        f"lastName='{profile['lastName']}'"
    )


def _group_summary(group: JSONDict) -> str:
    return f"id='{group['id']}', name='{group['name']}'"


def _event_summary(event: JSONDict) -> str:
    return (
        f"id='{event['id']}', "
        f"heading='{event['heading']}', "
        f"startTimestamp='{event['startTimestamp']}'"
    )


def _chat_summary(chat: JSONDict) -> str:
    msg_text = chat["message"].get("text", "")
    return (
        f"id='{chat['id']}', "
        f"timestamp='{chat['message']['timestamp']}', "
        f"text={_abbreviate(msg_text, length=64)}"
    )


def _post_summary(post: JSONDict) -> str:
    return (
        f"id='{post['id']}', timestamp='{post['timestamp']}', title='{post['title']}'"
    )


def _transaction_summary(transaction: JSONDict) -> str:
    return (
        f"id='{transaction['id']}', "
        f"timestamp='{transaction['paidAt']}', "
        f"payment_name='{transaction['paymentName']}', "
        f"name={transaction['paidByName']}"
    )


def _abbreviate(text: str, length: int) -> str:
    """Abbreviate long text, normalising line endings to escape characters."""
    escaped_text = repr(text)
    if len(text) > length:
        return f"{escaped_text[:length]}[…]"

    return escaped_text


if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    asyncio.run(main())
