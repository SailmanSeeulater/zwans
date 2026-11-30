"""Photos: what is known about a picture taken for a finding (the image stays on the camera).
"""

from fieldbook import ids
from fieldbook.errors import ValidationError
from fieldbook.models import Photo
from fieldbook.services import cascade
from fieldbook.services.base import Service
from fieldbook.text import require

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".heic")


def check_filename(filename: str) -> str:
    filename = require(filename, "A photo's file name")
    if "/" in filename or "\\" in filename:
        raise ValueError("A photo's file name has no folders in it")
    if not filename.lower().endswith(IMAGE_SUFFIXES):
        raise ValueError(f"{filename} is not a photo ({', '.join(IMAGE_SUFFIXES)})")
    return filename


class PhotoService(Service):
    table = "photos"

    def attach(
        self,
        finding_id: str,
        filename: str,
        caption: str = "",
        size_bytes: int = 0,
        taken_at: str | None = None,
    ) -> Photo:
        self.row(finding_id, "findings")
        if not isinstance(size_bytes, int) or size_bytes < 0:
            raise ValidationError("A photo's size is a whole number of bytes.")
        row = {
            "id": ids.next_id(self.store.keys("photos"), "photos"),
            "finding_id": finding_id,
            "filename": self.checked(check_filename, filename),
            "caption": str(caption or ""),
            "size_bytes": size_bytes,
            "taken_at": taken_at or self.clock(),
        }
        self.store.put("photos", row)
        self.emit("photo.added", row)
        return Photo.from_row(row)

    def get(self, photo_id: str) -> Photo:
        return Photo.from_row(self.row(photo_id))

    def for_finding(self, finding_id: str) -> list[Photo]:
        return [Photo.from_row(row) for row in self.store.find("photos", finding_id=finding_id)]

    def caption(self, photo_id: str, caption: str) -> Photo:
        row = self.row(photo_id)
        if row["caption"] != caption:
            row["caption"] = caption
            self.store.put("photos", row)
            self.emit("photo.changed", row, changed=["caption"])
        return Photo.from_row(row)

    def remove(self, photo_id: str) -> None:
        self.row(photo_id)
        cascade.remove_photo(self.store, self.bus, photo_id)

    def total_size(self) -> int:
        return sum(row.get("size_bytes", 0) for row in self.store.rows("photos"))
