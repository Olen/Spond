"""Change the value of a custom field for one member of a group.

Set `group_id` in config.py, and change the constants below to match a member
and a custom field in your group. Be careful: this changes the real member.
"""

import asyncio

from config import group_id, password, username

from spond import JSONDict, spond

FIRST_NAME = "Test"
FIELD_NAME = "Racing Category"
NEW_VALUE = "1"


def find_member(group: JSONDict, first_name: str) -> JSONDict | None:
    """Return the first member with the given first name."""
    for member in group["members"]:
        if member["firstName"] == first_name:
            return member
    return None


def find_field_id(group: JSONDict, field_name: str) -> str | None:
    """Return the id of the custom field with the given name."""
    for field in group["fieldDefs"]:
        if field["name"] == field_name:
            return field["id"]
    return None


async def main() -> None:
    s = spond.Spond(username=username, password=password)
    try:
        group = await s.get_group(group_id)
        member = find_member(group, FIRST_NAME)
        field_id = find_field_id(group, FIELD_NAME)

        if member is None:
            print(f"Could not find a member with first name {FIRST_NAME}")
        elif field_id is None:
            print(f"Could not find a custom field called {FIELD_NAME}")
        else:
            member["fields"][field_id] = NEW_VALUE
            await s.update_member(group_id, member)
            print(f"Updated {member['firstName']} {member['lastName']}")
    finally:
        await s.clientsession.close()


asyncio.run(main())
