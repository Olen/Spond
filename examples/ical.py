#!/usr/bin/env python3

import asyncio
from pathlib import Path

from config import password, username
from ics import Calendar, Event

from spond import spond

EXPORT_DIRPATH = Path("./exports")


async def main() -> None:
    c = Calendar()
    c.method = "PUBLISH"
    async with spond.Spond(username=username, password=password) as s:
        events = await s.get_events()

    for event in events:
        e = Event()
        e.uid = event.uid
        e.name = event.heading
        # Prefer the time to meet, so calendar subscribers see when to show up.
        e.begin = event.meetup_time or event.start_time
        e.end = event.end_time
        if event.updated is not None:
            e.sequence = int(event.updated.timestamp())
        e.description = event.description
        if event.cancelled:
            e.status = "Cancelled"
        if event.location is not None:
            parts = [event.location.feature, event.location.address]
            e.location = ", ".join(part for part in parts if part)
        c.events.add(e)

    EXPORT_DIRPATH.mkdir(exist_ok=True)
    ics_filepath = EXPORT_DIRPATH / "spond.ics"
    with ics_filepath.open("w") as out_file:
        out_file.writelines(c)


asyncio.run(main())
