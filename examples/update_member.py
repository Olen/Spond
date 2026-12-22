"""Change the value of a custom field for one member of a group.

Set `group_id` in config.py, and change the constants below to match a member
and a custom field in your group. Be careful: this changes the real member.
"""

import asyncio

from config import group_id, password, username

from spond import spond
from spond.group import Group
from spond.person import Member

FIRST_NAME = "Test"
FIELD_NAME = "Racing Category"
NEW_VALUE = "1"


def find_member(group: Group, first_name: str) -> Member | None:
    """Return the first member with the given first name."""
    for member in group.members:
        if member.first_name == first_name:
            return member
    return None


def find_field_id(group: Group, field_name: str) -> str | None:
    """Return the id of the custom field with the given name."""
    for field in group.field_defs:
        if field.name == field_name:
            return field.uid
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
            member.custom_fields = {**member.custom_fields, field_id: NEW_VALUE}
            data = member.model_dump(mode="json", exclude_unset=True)
            await s.update_member(group_id, data)
            print(f"Updated {member.full_name}")
    finally:
        await s.clientsession.close()


asyncio.run(main())
