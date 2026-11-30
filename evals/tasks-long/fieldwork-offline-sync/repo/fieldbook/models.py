"""The records, as frozen dataclasses.

The store keeps plain dicts ("rows"); services turn them into these objects on the way
out with `from_row`. Lists are copied so a caller can't change a row through an object.
"""

from dataclasses import dataclass, field, fields

SEVERITIES = ("low", "medium", "high", "critical")
INSPECTION_STATUSES = ("planned", "done", "cancelled")
FINDING_STATUSES = ("open", "closed")
QUESTION_KINDS = ("yesno", "number", "text", "choice")
YESNO = ("yes", "no", "n/a")


def _from_row(cls, row: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{key: value for key, value in row.items() if key in names})


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    address: str = ""
    region: str = ""
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    created_at: str = ""
    open_findings: int = 0
    last_inspected: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Site":
        return _from_row(cls, {**row, "tags": list(row.get("tags", []))})


@dataclass(frozen=True)
class Asset:
    id: str
    site_id: str
    name: str
    kind: str = ""
    serial: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Asset":
        return _from_row(cls, {**row, "tags": list(row.get("tags", []))})


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    kind: str = "yesno"
    choices: list[str] = field(default_factory=list)

    def to_row(self) -> dict:
        return {"key": self.key, "text": self.text, "kind": self.kind, "choices": self.choices}


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    questions: list[Question] = field(default_factory=list)
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Template":
        questions = [Question(**q) for q in row.get("questions", [])]
        return cls(row["id"], row["name"], questions, row.get("created_at", ""))

    def question(self, key: str) -> Question | None:
        for question in self.questions:
            if question.key == key:
                return question
        return None


@dataclass(frozen=True)
class Inspection:
    id: str
    site_id: str
    template_id: str
    asset_id: str | None = None
    inspector_id: str | None = None
    scheduled: str | None = None
    status: str = "planned"
    answers: dict = field(default_factory=dict)
    completed_on: str | None = None
    created_at: str = ""
    score: int | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Inspection":
        return _from_row(cls, {**row, "answers": dict(row.get("answers", {}))})


@dataclass(frozen=True)
class Finding:
    id: str
    inspection_id: str
    site_id: str
    title: str
    severity: str = "medium"
    status: str = "open"
    asset_id: str | None = None
    due: str | None = None
    closed_on: str | None = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Finding":
        return _from_row(cls, {**row, "tags": list(row.get("tags", []))})


@dataclass(frozen=True)
class Photo:
    id: str
    finding_id: str
    filename: str
    caption: str = ""
    size_bytes: int = 0
    taken_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Photo":
        return _from_row(cls, row)


@dataclass(frozen=True)
class Inspector:
    id: str
    name: str
    email: str = ""
    active: bool = True

    @classmethod
    def from_row(cls, row: dict) -> "Inspector":
        return _from_row(cls, row)


MODELS = {
    "sites": Site,
    "assets": Asset,
    "templates": Template,
    "inspections": Inspection,
    "findings": Finding,
    "photos": Photo,
    "inspectors": Inspector,
}


def to_object(table: str, row: dict):
    return MODELS[table].from_row(row)
