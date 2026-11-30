"""Notes about a candidate: free text, editable and deletable."""

from hirelane import ids
from hirelane.errors import InvalidValue
from hirelane.models import Note
from hirelane.services.base import Service
from hirelane.services.candidates import CandidateService


class NoteService(Service):
    def __init__(self, *args, candidates: CandidateService) -> None:
        super().__init__(*args)
        self.candidates = candidates

    def add(self, candidate_id: str, text: str) -> Note:
        self.candidates.active_row(candidate_id)
        row = {
            "id": ids.next_id(self.store, "notes"),
            "candidate_id": candidate_id,
            "text": self._text(text),
            "at": self.clock(),
            "edited_at": None,
        }
        self.store.put("notes", row)
        self.publish("note.added", row["id"], candidate_id)
        return Note.from_row(row)

    def get(self, note_id: str) -> Note:
        return Note.from_row(self.row("notes", note_id, "note"))

    def for_candidate(self, candidate_id: str) -> list[Note]:
        return [Note.from_row(row) for row in self.store.find("notes", candidate_id=candidate_id)]

    def edit(self, note_id: str, text: str) -> Note:
        row = self.row("notes", note_id, "note")
        row["text"] = self._text(text)
        row["edited_at"] = self.clock()
        self.store.put("notes", row)
        self.publish("note.edited", note_id, row["candidate_id"])
        return Note.from_row(row)

    def delete(self, note_id: str) -> None:
        row = self.row("notes", note_id, "note")
        self.store.delete("notes", note_id)
        self.publish("note.deleted", note_id, row["candidate_id"])

    @staticmethod
    def _text(text: str) -> str:
        text = text.strip()
        if not text:
            raise InvalidValue("A note can't be empty.")
        return text
