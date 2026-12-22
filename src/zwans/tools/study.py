"""The Study tool: learn a topic properly before working on it (study.py has the rules)."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from zwans import study as studies
from zwans.events import Event, StudyChanged
from zwans.study import METHOD, Study, StudyError
from zwans.tools.base import ToolContext, ToolError, ToolOutput

NONE = "There's no study going on. Start one with action start, a topic and questions."


class StudyInput(BaseModel):
    action: Literal["start", "ask", "note", "show", "finish", "keep", "read", "drop"] = Field(
        description=(
            "start a study (topic, why, questions); ask adds questions; note records one "
            "finding (question, finding, source); show gives it as it stands; finish ends it "
            "(summary, use, pitfalls, checked, unsure); keep saves a finished one as a guide "
            "for later sessions; read loads a guide kept before (topic); drop gives it up."
        )
    )
    topic: str = Field(default="", max_length=120, description="What to study, in a few words.")
    why: str = Field(default="", max_length=500, description="What the task needs it for.")
    questions: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="What you'd need to know and don't, each as a question.",
    )
    question: int = Field(default=0, description="For note: the number of the question.")
    finding: str = Field(
        default="", max_length=6_000, description="For note: what you learned, in your own words."
    )
    source: str = Field(
        default="",
        max_length=500,
        description="For note: the number of the source you read it in, or its address.",
    )
    summary: str = Field(
        default="", max_length=2_500, description="For finish: explain it, as to a colleague."
    )
    use: str = Field(
        default="",
        max_length=2_000,
        description="For finish: how to apply it, with a small working example to copy.",
    )
    pitfalls: str = Field(default="", max_length=2_000, description="For finish: what goes wrong.")
    checked: str = Field(
        default="", max_length=1_500, description="For finish: what you ran, and what it showed."
    )
    unsure: str = Field(
        default="", max_length=1_500, description="For finish: what you couldn't establish."
    )
    no_repo: str = Field(
        default="", max_length=300, description="For finish: why no repository was worth reading."
    )


class Holder(Protocol):
    """The session whose study it is."""

    study: Study | None

    def emit(self, event: Event) -> None: ...


class StudyTool:
    name = "Study"
    description = (
        "Learn a topic before you work on it. Use it when a task rests on something you can't "
        "explain with confidence: a library, format, protocol or field you know little about, "
        "a name you don't recognize, or something newer than your training. Don't guess at "
        "those. Start with the questions you'd need answered; Zwans then keeps track of what "
        "you open and what you find, and keeps it all through compactions. Not for what you "
        "know well, or what one look at the docs settles."
    )
    input_model = StudyInput
    read_only = False

    def __init__(
        self, home: Path, session: str = "", today: Callable[[], date] = date.today
    ) -> None:
        self.home = home
        self.session = session
        self.today = today
        self.parent: Holder | None = None  # set by the Session it's given to

    def only_reads(self, args: dict[str, Any]) -> bool:
        """Every step but `keep`, which leaves something for later sessions, stays within this
        one and changes no files."""
        return args.get("action") != "keep"

    async def preview(self, args: StudyInput, ctx: ToolContext) -> str | None:
        """The guide that would be kept, for the person to read before saying yes."""
        study = self.parent.study if self.parent is not None else None
        if args.action != "keep" or study is None or study.status != "finished":
            return None
        text = study.guide(self.today(), self.session)
        lines = [f"+{line}" for line in text.splitlines()]
        name = f"{studies.FOLDER}/{studies.slug_of(study.topic)}.md"
        return "\n".join(["--- /dev/null", f"+++ b/{name}", f"@@ -0,0 +1,{len(lines)} @@", *lines])

    async def run(self, args: StudyInput, ctx: ToolContext) -> ToolOutput:
        holder = self.parent
        if holder is None:
            raise ToolError("A study belongs to a session, and there isn't one here.")
        try:
            return ToolOutput(content=self._do(args, holder))
        except StudyError as exc:
            raise ToolError(str(exc)) from exc

    def _do(self, args: StudyInput, holder: Holder) -> str:
        if args.action == "read":
            return studies.read_guide(self.home, args.topic)
        if args.action == "start":
            return self._start(args, holder)
        study = holder.study
        if study is None:
            raise StudyError(NONE)
        said = self._step(args, study)
        if args.action != "show":
            holder.emit(StudyChanged(step=args.action, study=study.progress()))
        return said

    def _start(self, args: StudyInput, holder: Holder) -> str:
        topic = " ".join(args.topic.split())
        questions = [" ".join(q.split()) for q in args.questions if q.strip()]
        if not topic or not questions:
            raise StudyError("A study needs a topic, and at least one question to answer.")
        if holder.study is not None and holder.study.status == "active":
            raise StudyError(
                f"You're still studying {holder.study.topic}. Finish or drop it first."
            )
        study = Study(topic=topic, why=" ".join(args.why.split()), questions=questions)
        holder.study = study
        holder.emit(StudyChanged(step="start", study=study.progress()))
        numbered = "\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1))
        said = f"Studying {topic}. The questions:\n{numbered}\n\n{METHOD}"
        slug = studies.slug_of(topic)
        if any(guide.slug == slug for guide in studies.guides(self.home)):
            said += (
                f"\n\nA guide on {slug} was kept before. Load it first with action read: it may "
                "answer some of this, though what it says could be out of date."
            )
        return said

    def _step(self, args: StudyInput, study: Study) -> str:
        match args.action:
            case "ask":
                study.ask([" ".join(q.split()) for q in args.questions])
                return f"Added. There are {len(study.questions)} questions."
            case "note":
                finding, source = args.finding.strip(), args.source.strip()
                if not finding or not source:
                    raise StudyError("A note needs a finding, and the source you read it in.")
                noted = study.note(args.question, finding, source).question
                where = f"under question {noted}" if noted else "under no question: give its number"
                left = study.missing(checked="-", unsure="")
                if not left:
                    return f"Noted {where}. That's enough: finish the study."
                return f"Noted {where}. Still to do:\n" + "\n".join(f"- {w}" for w in left)
            case "finish":
                lacks = study.finish(
                    args.summary.strip(),
                    args.use.strip(),
                    args.pitfalls.strip(),
                    args.checked.strip(),
                    args.unsure.strip(),
                    args.no_repo.strip(),
                )
                said = (
                    "Finished. Work from this understanding now. If it would help a later "
                    "session, save it with action keep."
                )
                if lacks:
                    short = "\n".join(f"- {what}" for what in lacks)
                    said += f"\nIt was taken without these, and says so:\n{short}"
                return said
            case "keep":
                if study.status != "finished":
                    raise StudyError("Finish the study first.")
                path = studies.keep(self.home, study, self.today(), self.session)
                return f"Kept as {path}. Later sessions can load it with action read."
            case "drop":
                study.status = "dropped"
                return f"Dropped the study of {study.topic}."
            case _:
                return study.render()
