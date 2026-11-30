"""CSV exports, for spreadsheets and for moving data to other systems.

The columns are fixed and the same ones the importers read, so an export can be imported
again: titles (`id,title,author,isbn,year,subjects,copies`), members
(`id,name,card,email,branch,status,blocked_until,language`) and loans
(`id,barcode,title,member,card,out_on,due_on,returned_on,renewals`). Dates are ISO days.
Exports are for machines: the column names and values are never translated.
"""

import csv
import io

TITLE_COLUMNS = ["id", "title", "author", "isbn", "year", "subjects", "copies"]
MEMBER_COLUMNS = [
    "id",
    "name",
    "card",
    "email",
    "branch",
    "status",
    "blocked_until",
    "language",
]
LOAN_COLUMNS = [
    "id",
    "barcode",
    "title",
    "member",
    "card",
    "out_on",
    "due_on",
    "returned_on",
    "renewals",
]


def _csv(columns: list[str], rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: "" if row.get(key) is None else row[key] for key in columns})
    return out.getvalue()


def titles_csv(library) -> str:
    rows = []
    for title in library.catalogue.titles():
        rows.append(
            {
                "id": title.id,
                "title": title.title,
                "author": title.author,
                "isbn": title.isbn,
                "year": title.year,
                "subjects": ";".join(title.subjects),
                "copies": len(library.catalogue.lendable(title.id)),
            }
        )
    return _csv(TITLE_COLUMNS, rows)


def members_csv(library) -> str:
    rows = []
    for row in library.store.rows("members"):
        branch = library.store.get("branches", row["branch_id"]) if row["branch_id"] else None
        rows.append({**row, "branch": branch["code"] if branch else ""})
    return _csv(MEMBER_COLUMNS, rows)


def loans_csv(library, include_returned: bool = True) -> str:
    rows = []
    for loan in library.loans.all():
        if not include_returned and not loan.open:
            continue
        copy = library.catalogue.copy(loan.copy_id)
        member = library.members.get(loan.member_id)
        rows.append(
            {
                "id": loan.id,
                "barcode": copy.barcode,
                "title": library.catalogue.title(copy.title_id).title,
                "member": member.name,
                "card": member.card,
                "out_on": loan.out_on.isoformat(),
                "due_on": loan.due_on.isoformat(),
                "returned_on": loan.returned_on.isoformat() if loan.returned_on else "",
                "renewals": loan.renewals,
            }
        )
    return _csv(LOAN_COLUMNS, rows)
