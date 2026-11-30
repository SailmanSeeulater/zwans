"""What to tell the person at the desk to do with a copy that just came free."""

from shelfwise.services.holds import Route


def route_lines(library, route: Route) -> list[str]:
    barcode = route.copy.barcode
    if route.kind == "hold_shelf":
        member = library.member(route.hold.member_id)
        return [f"Put {barcode} on the hold shelf for {member.name} (hold {route.hold.id})."]
    if route.kind == "transfer":
        target = library.branch(route.transfer.to_branch)
        if route.hold is not None:
            return [f"Send {barcode} to {target.name} for hold {route.hold.id}."]
        return [f"Send {barcode} home to {target.name}."]
    return [f"Put {barcode} back on the shelf."]
