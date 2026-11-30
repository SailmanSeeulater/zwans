"""`shelfwise export member ID`: everything about one member as JSON, for subject access
requests. Keys are fixed English names and dates are ISO days; notices are included as
they were written."""

import json


def member_document(library, ref: str) -> dict:
    member = library.members.get(ref)
    loans = []
    for loan in library.loans.of_member(member.id, include_returned=True):
        copy = library.catalogue.copy(loan.copy_id)
        loans.append(
            {
                **loan.to_row(),
                "barcode": copy.barcode,
                "title": library.catalogue.title(copy.title_id).title,
            }
        )
    holds = [
        {**hold.to_row(), "title": library.catalogue.title(hold.title_id).title}
        for hold in library.holds.of_member(member.id, live_only=False)
    ]
    notices = [notice.to_row() for notice in library.notices.all(member.id)]
    return {"member": member.to_row(), "loans": loans, "holds": holds, "notices": notices}


def member_json(library, ref: str) -> str:
    return json.dumps(member_document(library, ref), indent=2, ensure_ascii=False) + "\n"
