"""Inspection templates: a named checklist of questions.

A question has a key (lower case, used in answers and exports), a text and a kind:
`yesno` (answered "yes", "no" or "n/a"), `number`, `text` or `choice` (one of its choices).
Questions can be given as dicts or as "key: text" strings, which make yes/no questions.
"""

import re

from fieldbook import ids
from fieldbook.errors import InUse, ValidationError
from fieldbook.models import QUESTION_KINDS, Template
from fieldbook.services.base import Service
from fieldbook.text import fold, require

KEY = re.compile(r"^[a-z][a-z0-9_]*$")


def parse_question(spec) -> dict:
    if isinstance(spec, str):
        key, sep, text = spec.partition(":")
        if not sep:
            raise ValueError(f"A question needs 'key: text', not {spec!r}")
        spec = {"key": key.strip(), "text": text.strip()}
    key = str(spec.get("key", "")).strip()
    if not KEY.match(key):
        raise ValueError(f"{key!r} is not a question key (lower case letters, digits, _)")
    kind = spec.get("kind", "yesno")
    if kind not in QUESTION_KINDS:
        raise ValueError(f"A question's kind is one of {', '.join(QUESTION_KINDS)}")
    choices = [str(choice) for choice in spec.get("choices", [])]
    if kind == "choice" and not choices:
        raise ValueError(f"Question {key} is a choice but has no choices")
    return {"key": key, "text": require(spec.get("text"), "A question's text"), "kind": kind,
            "choices": choices if kind == "choice" else []}


class TemplateService(Service):
    table = "templates"

    def _questions(self, specs) -> list[dict]:
        questions = [self.checked(parse_question, spec) for spec in specs]
        keys = [q["key"] for q in questions]
        if len(set(keys)) != len(keys):
            raise ValidationError("Question keys must be different.")
        return questions

    def _check_name(self, name: str, own_id: str | None = None) -> str:
        name = self.checked(require, name, "A template's name")
        for row in self.store.rows("templates"):
            if row["id"] != own_id and fold(row["name"]) == fold(name):
                raise ValidationError(f"There is already a template called {row['name']}.")
        return name

    def create(self, name: str, questions) -> Template:
        row = {
            "id": ids.next_id(self.store.keys("templates"), "templates"),
            "name": self._check_name(name),
            "questions": self._questions(questions),
            "created_at": self.clock(),
        }
        self.store.put("templates", row)
        self.emit("template.added", row)
        return Template.from_row(row)

    def get(self, template_id: str) -> Template:
        return Template.from_row(self.row(template_id))

    def all(self) -> list[Template]:
        return [Template.from_row(row) for row in self.store.rows("templates")]

    def by_name(self, name: str) -> Template | None:
        for row in self.store.rows("templates"):
            if fold(row["name"]) == fold(name):
                return Template.from_row(row)
        return None

    def rename(self, template_id: str, name: str) -> Template:
        row = self.row(template_id)
        name = self._check_name(name, template_id)
        if row["name"] != name:
            row["name"] = name
            self.store.put("templates", row)
            self.emit("template.changed", row, changed=["name"])
        return Template.from_row(row)

    def add_question(self, template_id: str, spec) -> Template:
        row = self.row(template_id)
        row["questions"] = self._questions([*row["questions"], spec])
        self.store.put("templates", row)
        self.emit("template.changed", row, changed=["questions"])
        return Template.from_row(row)

    def remove(self, template_id: str) -> None:
        row = self.row(template_id)
        used = self.store.find("inspections", template_id=template_id)
        if used:
            raise InUse(f"Template {template_id} is used by {len(used)} inspection(s).")
        self.store.delete("templates", template_id)
        self.emit("template.removed", row)
