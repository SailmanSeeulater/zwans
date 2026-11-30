"""What to tell the person at the desk to do with a copy that just came free."""

from shelfwise.i18n import Translator
from shelfwise.services.holds import Route


def route_lines(library, route: Route, t: Translator) -> list[str]:
    barcode = route.copy.barcode
    if route.kind == "hold_shelf":
        member = library.member(route.hold.member_id)
        return [t("route.hold_shelf", barcode=barcode, member=member.name, hold=route.hold.id)]
    if route.kind == "transfer":
        target = library.branch(route.transfer.to_branch)
        if route.hold is not None:
            return [t("route.to_hold", barcode=barcode, branch=target.name, hold=route.hold.id)]
        return [t("route.home", barcode=barcode, branch=target.name)]
    return [t("route.shelf", barcode=barcode)]
