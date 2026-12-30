#!/usr/bin/env python3

import asyncio
from pathlib import Path

from config import password, username
from ics import Calendar, Event

from spond import spond

EXPORT_DIRPATH = Path("./exports")


async def main() -> None:
    async with spond.Spond(username=username, password=password) as s:
        c = Calendar()
        c.method = "PUBLISH"
        events = await s.get_events()
        EXPORT_DIRPATH.mkdir(exist_ok=True)
        ics_filepath = EXPORT_DIRPATH / "spond.ics"

        for event in events:
            e = Event()
            e.uid = event["id"]
            e.name = event["heading"]
            # Match events expose two start times: `startTimestamp` is the
            # kickoff, while `meetupTimestamp` is when participants are expected
            # to arrive (Norwegian: "oppmøtetid"). Training events only have
            # `startTimestamp`. We prefer the meet-up time so calendar
            # subscribers see when to show up, and fall back to kickoff.
            e.begin = event.get("meetupTimestamp", event["startTimestamp"])
            e.end = event["endTimestamp"]
            e.sequence = event["updated"]
            e.description = event.get("description")
            if "cancelled" in event and event["cancelled"]:
                e.status = "Cancelled"
            if "location" in event:
                e.location = f"{event['location'].get('feature')}, {event['location'].get('address')}"
            c.events.add(e)

        with ics_filepath.open("w") as out_file:
            out_file.writelines(c)


loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
asyncio.run(main())
