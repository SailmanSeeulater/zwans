"""Outside vendors that orders can be handed to (a lift company, a glazier...)."""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.models import CATEGORIES, Vendor
from fixit.services.base import Service
from fixit.text import clean


class VendorService(Service):
    def create(self, name: str, categories=(), email: str = "") -> Vendor:
        name = clean(name)
        if not name:
            raise ValidationError("A vendor needs a name.")
        for category in categories:
            if category not in CATEGORIES:
                raise ValidationError(f"{category!r} is not a category.")
        vendor = Vendor(
            id=ids.next_id(self.store, "vendors"),
            name=name,
            email=clean(email).lower(),
            categories=list(dict.fromkeys(categories)),
        )
        self.store.put("vendors", vendor.to_row())
        return vendor

    def get(self, vendor_id: str) -> Vendor:
        row = self.store.get("vendors", vendor_id)
        if row is None:
            raise NotFound("vendor", vendor_id)
        return Vendor.from_row(row)

    def all(self) -> list[Vendor]:
        return [Vendor.from_row(row) for row in self.store.rows("vendors")]
