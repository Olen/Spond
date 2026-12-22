"""Use Spond 'get' functions to summarise available data.

Intended as a simple end-to-end test for assurance when making changes, where there are
gaps in test suite coverage.

Doesn't yet use `get_person(user)` or any `send_`, `update_` methods.
"""

import asyncio
import tempfile

from config import club_id, password, username
from spond import club, spond
from spond.chat import Chat

MAX_EVENTS = 10
MAX_CHATS = 10
MAX_POSTS = 10
MAX_TRANSACTIONS = 10


async def main() -> None:
    async with spond.Spond(username=username, password=password) as s:
        await show_spond(s)
    async with club.SpondClub(username=username, password=password) as sc:
        await show_club(sc)


async def show_spond(s: spond.Spond) -> None:
    # Profile
    print("\nGetting profile...")
    profile = await s.get_profile()
    print(profile)

    # Groups
    print("\nGetting all groups...")
    groups = await s.get_groups()
    print(f"{len(groups)} groups:")
    for i, group in enumerate(groups):
        print(f"[{i}] {group}")

    # Events
    print(f"\nGetting up to {MAX_EVENTS} events...")
    events = await s.get_events(max_events=MAX_EVENTS)
    print(f"{len(events)} events:")
    for i, event in enumerate(events):
        print(f"[{i}] {event}")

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
        print(f"[{i}] {post}")

    # Single-event fetch (uses the singular `sponds/{uid}` endpoint)
    print("\nGetting the first event by id...")
    e = events[0]
    event = await s.get_event(e.uid)
    print(event)

    # Attendance export
    print("\nGetting attendance report for the first event...")
    data = await event.get_attendance_xlsx()
    with tempfile.NamedTemporaryFile(
        mode="wb",
        suffix=".xlsx",
        delete=False,
    ) as temp_file:
        temp_file.write(data)
        print(f"Check out {temp_file.name}")


async def show_club(sc: club.SpondClub) -> None:
    print(f"\nGetting up to {MAX_TRANSACTIONS} transactions...")

    # Transactions
    transactions = await sc.get_transactions(
        club_uid=club_id,
        max_items=MAX_TRANSACTIONS,
    )
    print(f"{len(transactions)} transactions:")
    for i, t in enumerate(transactions):
        print(f"[{i}] {t}")


def _chat_summary(chat: Chat) -> str:
    if chat.message is None:
        return str(chat)
    text = _abbreviate(chat.message.text, length=64)
    return f"{chat}, timestamp='{chat.message.timestamp}', text={text}"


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
