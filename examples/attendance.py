import argparse
import asyncio
import csv
import re
from datetime import datetime
from pathlib import Path

from config import password, username

from spond import PersonNotFoundError, spond
from spond.event import Event

EXPORT_DIRPATH = Path("./exports")


def _local_midnight(text: str) -> datetime:
    """Return the start of the given day, in the time zone of this computer."""
    return datetime.strptime(text, "%Y-%m-%d").astimezone()


parser = argparse.ArgumentParser(
    description="Creates an attendance.csv for organizers of events."
)
parser.add_argument(
    "-f",
    "--from",
    help="First date to query for. Date is included in results (format YYYY-MM-DD)",
    type=_local_midnight,
    dest="f",
)
parser.add_argument(
    "-t",
    "--to",
    help="Last date to query for. Date is excluded from results (format YYYY-MM-DD)",
    type=_local_midnight,
    dest="t",
)
parser.add_argument(
    "-a", help="Also include all members", default=False, action="store_true"
)
args = parser.parse_args()


async def main() -> None:
    EXPORT_DIRPATH.mkdir(exist_ok=True)
    async with spond.Spond(username=username, password=password) as session:
        events = await session.get_events(min_start=args.f, max_start=args.t)
        for event in events:
            await _write_attendance(session, event)


async def _write_attendance(session: spond.Spond, event: Event) -> None:
    """Write a CSV file with the answers for one event."""
    base_filename = _sanitise_filename(f"{event.start_time}-{event.heading}")
    filepath = EXPORT_DIRPATH / f"{base_filename}.csv"
    with filepath.open("w", newline="") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(["Start", "End", "Description", "Name", "Answer", "Organizer"])
        event_columns = [event.start_time, event.end_time, event.heading]

        for owner in event.owners:
            name = await _derive_member_name(session, owner.uid)
            writer.writerow([*event_columns, name, owner.response, "X"])

        if args.a:
            answers = {
                "accepted": event.responses.accepted_uids,
                "declined": event.responses.declined_uids,
                "unanswered": event.responses.unanswered_uids,
                "unconfirmed": event.responses.unconfirmed_uids,
                "waitinglist": event.responses.waiting_list_uids,
            }
            for answer, member_uids in answers.items():
                for member_uid in member_uids:
                    name = await _derive_member_name(session, member_uid)
                    writer.writerow([*event_columns, name, answer])


async def _derive_member_name(session: spond.Spond, uid: str) -> str:
    """Return full name, or id if member can't be matched."""
    try:
        person = await session.get_person(uid)
    except PersonNotFoundError:
        return uid
    return person.full_name


def _sanitise_filename(input_str: str) -> str:
    """Strip leading/trailing whitespace, spaces to underscores, remove chars not
    alphanumeric/underscore/hyphen."""
    output_str = str(input_str).strip().replace(" ", "_")
    return re.sub(r"(?u)[^-\w.]", "", output_str)


loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
asyncio.run(main())
