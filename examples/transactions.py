import argparse
import asyncio
import csv
from pathlib import Path

from config import club_id, password, username

from spond.club import SpondClub

EXPORT_DIRPATH = Path("./exports")

parser = argparse.ArgumentParser(
    description="Creates an transactions.csv to keep track of payments accessible on Spond Club"
)
parser.add_argument(
    "-m",
    "--max",
    help="The max number of transactions to query for",
    type=int,
    dest="max",
    default=1000,
)

args = parser.parse_args()


async def main() -> None:
    async with SpondClub(username=username, password=password) as s:
        transactions = await s.get_transactions(club_uid=club_id, max_items=args.max)
    if not transactions:
        print("No transactions found.")
        return

    EXPORT_DIRPATH.mkdir(exist_ok=True)
    csv_filepath = EXPORT_DIRPATH / "transactions.csv"
    rows = [t.model_dump(mode="json", exclude_unset=True) for t in transactions]
    # Spond leaves out empty fields, so the rows can have different fields.
    header = list(dict.fromkeys(name for row in rows for name in row))

    with csv_filepath.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Collected {len(transactions)} transactions. Written to {csv_filepath}")


asyncio.run(main())
