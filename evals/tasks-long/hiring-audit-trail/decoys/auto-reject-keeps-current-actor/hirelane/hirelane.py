"""`Hirelane`: the one object the CLI, the importer, the jobs and the tests go through.

It owns the store, the event bus, the in-memory indexes and the services, wires them
together, and runs every change as one undoable, audited operation, made by its actor.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from hirelane.audit import (
    DEFAULT_ACTOR,
    AuditEntry,
    AuditTrail,
    check_actor,
    forget_in_trail,
    personal_strings,
)
from hirelane.clock import Clock, system_clock
from hirelane.config import Settings, load_settings
from hirelane.events import Bus
from hirelane.index import Board, SearchIndex
from hirelane.models import (
    Application,
    Candidate,
    Interview,
    Job,
    Note,
    Offer,
    OutboxMessage,
    Referral,
    Scorecard,
)
from hirelane.services.applications import ApplicationService
from hirelane.services.candidates import CandidateService
from hirelane.services.forget import ForgetService
from hirelane.services.interviews import InterviewService
from hirelane.services.jobs import JobService
from hirelane.services.notes import NoteService
from hirelane.services.notifier import Notifier
from hirelane.services.offers import OfferService
from hirelane.services.referrals import ReferralService
from hirelane.services.scorecards import ScorecardService
from hirelane.services.tags import TagService
from hirelane.services.undo import UndoLog
from hirelane.store import Store


class Hirelane:
    def __init__(
        self,
        store: Store,
        clock: Clock = system_clock,
        settings: Settings | None = None,
        actor: str = DEFAULT_ACTOR,
    ) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings or Settings()
        self.bus = Bus()
        self.undo_log = UndoLog(store, clock, self.settings.undo_limit)
        self.trail = AuditTrail(store, clock)
        self._actor = check_actor(actor)

        self.search_index = SearchIndex(store)
        self.board_index = Board(store)
        self.notifier = Notifier(store, clock, self.settings)

        args = (store, self.bus, clock, self.settings)
        self.jobs = JobService(*args)
        self.candidates = CandidateService(*args)
        self.tagging = TagService(*args, candidates=self.candidates)
        self.applications_service = ApplicationService(
            *args, candidates=self.candidates, jobs=self.jobs
        )
        self.interviews_service = InterviewService(*args, applications=self.applications_service)
        self.scorecards_service = ScorecardService(*args, interviews=self.interviews_service)
        self.offers_service = OfferService(*args, applications=self.applications_service)
        self.notes_service = NoteService(*args, candidates=self.candidates)
        self.referrals_service = ReferralService(*args, candidates=self.candidates, jobs=self.jobs)
        self.forgetting = ForgetService(*args)

        self.search_index.attach(self.bus)
        self.board_index.attach(self.bus)
        self.notifier.attach(self.bus)
        self.rebuild_indexes()

    @classmethod
    def memory(
        cls,
        clock: Clock = system_clock,
        settings: Settings | None = None,
        actor: str = DEFAULT_ACTOR,
    ) -> "Hirelane":
        return cls(Store.memory(), clock, settings, actor)

    @classmethod
    def open(
        cls,
        path: str | Path,
        clock: Clock = system_clock,
        settings: Settings | None = None,
        actor: str = DEFAULT_ACTOR,
    ) -> "Hirelane":
        path = Path(path)
        if settings is None:
            settings = load_settings(path.with_name("hirelane.toml"))
        return cls(Store.open(path), clock, settings, actor)

    # -- who is acting ----------------------------------------------------------------

    @property
    def actor(self) -> str:
        return self._actor

    @actor.setter
    def actor(self, name: str) -> None:
        self._actor = check_actor(name)

    @contextmanager
    def acting_as(self, name: str) -> Iterator[None]:
        """Make the changes in the block as `name`, then go back to the previous actor."""
        previous = self._actor
        self._actor = check_actor(name)
        try:
            yield
        finally:
            self._actor = previous

    def save(self) -> Path:
        return self.store.save()

    def rebuild_indexes(self) -> None:
        self.search_index.rebuild()
        self.board_index.rebuild()

    @contextmanager
    def operation(self, label: str, action: str) -> Iterator[None]:
        """Run a group of changes as one undo step and one audited operation; if anything
        fails, none of it sticks and nothing is recorded."""
        try:
            with (
                self.trail.recording(action, self._actor),
                self.undo_log.operation(label, self._actor),
            ):
                yield
        except Exception:
            if not self.undo_log.busy:
                self.rebuild_indexes()
            raise

    @contextmanager
    def audited(self, action: str) -> Iterator[None]:
        """An audited operation that isn't an undo step (undo itself, reminders)."""
        with self.trail.recording(action, self._actor):
            yield

    def audit(
        self,
        record: str | None = None,
        candidate: str | None = None,
        actor: str | None = None,
        action: str | None = None,
        since: str | None = None,
    ) -> list[AuditEntry]:
        return self.trail.entries(record, candidate, actor, action, since)

    # -- jobs -------------------------------------------------------------------------

    def add_job(self, title: str, **details) -> Job:
        with self.operation("add job", "job.create"):
            return self.jobs.create(title, **details)

    def job(self, job_id: str) -> Job:
        return self.jobs.get(job_id)

    def list_jobs(self, status: str | None = None) -> list[Job]:
        return self.jobs.all(status)

    def update_job(self, job_id: str, **changes) -> Job:
        with self.operation("update job", "job.update"):
            return self.jobs.update(job_id, **changes)

    def close_job(self, job_id: str) -> Job:
        with self.operation("close job", "job.close"):
            return self.jobs.close(job_id)

    def reopen_job(self, job_id: str) -> Job:
        with self.operation("reopen job", "job.reopen"):
            return self.jobs.reopen(job_id)

    def board(self, job_id: str) -> dict[str, list[str]]:
        self.jobs.get(job_id)
        counts = self.board_index.counts(job_id)
        return {stage: self.board_index.column(job_id, stage) for stage in counts}

    # -- candidates -------------------------------------------------------------------

    def add_candidate(self, name: str, **details) -> Candidate:
        with self.operation("add candidate", "candidate.create"):
            return self.candidates.create(name, **details)

    def candidate(self, candidate_id: str) -> Candidate:
        return self.candidates.get(candidate_id)

    def list_candidates(self, include_forgotten: bool = False) -> list[Candidate]:
        return self.candidates.all(include_forgotten)

    def update_candidate(self, candidate_id: str, **changes) -> Candidate:
        with self.operation("update candidate", "candidate.update"):
            return self.candidates.update(candidate_id, **changes)

    def find_by_email(self, address: str) -> list[Candidate]:
        return self.candidates.find_by_email(address)

    def tag(self, candidate_id: str, *tags: str) -> Candidate:
        with self.operation("tag", "candidate.tag"):
            return self.tagging.add(candidate_id, tags)

    def untag(self, candidate_id: str, *tags: str) -> Candidate:
        with self.operation("untag", "candidate.untag"):
            return self.tagging.remove(candidate_id, tags)

    def bulk_tag(self, candidate_ids: list[str], tag: str) -> list[Candidate]:
        with self.operation("tag candidates", "candidate.tag"):
            return [self.tagging.add(candidate_id, [tag]) for candidate_id in candidate_ids]

    def tagged(self, tag: str) -> list[Candidate]:
        return self.tagging.tagged(tag)

    def tag_counts(self) -> dict[str, int]:
        return self.tagging.counts()

    def forget_candidate(self, candidate_id: str) -> Candidate:
        strings = personal_strings(self.store, candidate_id)
        with self.operation("forget candidate", "candidate.forget"):
            candidate = self.forgetting.forget(candidate_id)
        forget_in_trail(self.store, candidate_id, strings)
        self.undo_log.clear()
        return candidate

    # -- applications -----------------------------------------------------------------

    def apply(self, candidate_id: str, job_id: str) -> Application:
        with self.operation("apply", "application.create"):
            return self.applications_service.create(candidate_id, job_id)

    def application(self, application_id: str) -> Application:
        return self.applications_service.get(application_id)

    def applications(
        self, candidate_id: str | None = None, job_id: str | None = None, stage: str | None = None
    ) -> list[Application]:
        return self.applications_service.all(candidate_id, job_id, stage)

    def move(self, application_id: str, stage: str) -> Application:
        with self.operation("move", "application.move"):
            return self.applications_service.move(application_id, stage)

    def reject(self, application_id: str, reason: str = "") -> Application:
        with self.operation("reject", "application.reject"):
            return self.applications_service.reject(application_id, reason)

    def bulk_reject(self, application_ids: list[str], reason: str = "") -> list[Application]:
        with self.operation("reject applications", "application.reject"):
            return [
                self.applications_service.reject(application_id, reason)
                for application_id in application_ids
            ]

    def withdraw(self, application_id: str) -> Application:
        with self.operation("withdraw", "application.withdraw"):
            return self.applications_service.withdraw(application_id)

    # -- interviews and scorecards ----------------------------------------------------

    def schedule_interview(
        self, application_id: str, at: str, interviewer: str, **details
    ) -> Interview:
        with self.operation("schedule interview", "interview.schedule"):
            return self.interviews_service.schedule(application_id, at, interviewer, **details)

    def interview(self, interview_id: str) -> Interview:
        return self.interviews_service.get(interview_id)

    def interviews(
        self, application_id: str | None = None, interviewer: str | None = None
    ) -> list[Interview]:
        return self.interviews_service.all(application_id, interviewer)

    def reschedule_interview(self, interview_id: str, at: str) -> Interview:
        with self.operation("reschedule interview", "interview.reschedule"):
            return self.interviews_service.reschedule(interview_id, at)

    def cancel_interview(self, interview_id: str) -> Interview:
        with self.operation("cancel interview", "interview.cancel"):
            return self.interviews_service.cancel(interview_id)

    def complete_interview(self, interview_id: str) -> Interview:
        with self.operation("complete interview", "interview.complete"):
            return self.interviews_service.complete(interview_id)

    def submit_scorecard(
        self, interview_id: str, interviewer: str, rating: int, recommendation: str, comments=""
    ) -> Scorecard:
        with self.operation("submit scorecard", "scorecard.submit"):
            return self.scorecards_service.submit(
                interview_id, interviewer, rating, recommendation, comments
            )

    def scorecards(self, interview_id: str | None = None) -> list[Scorecard]:
        return self.scorecards_service.all(interview_id)

    def merge_scorecards(self, keep_id: str, other_id: str) -> Scorecard:
        with self.operation("merge scorecards", "scorecard.merge"):
            return self.scorecards_service.merge(keep_id, other_id)

    # -- offers -----------------------------------------------------------------------

    def create_offer(self, application_id: str, salary: int, start_date: str) -> Offer:
        with self.operation("create offer", "offer.create"):
            return self.offers_service.create(application_id, salary, start_date)

    def offer(self, offer_id: str) -> Offer:
        return self.offers_service.get(offer_id)

    def offers(self, application_id: str | None = None) -> list[Offer]:
        return self.offers_service.all(application_id)

    def send_offer(self, offer_id: str) -> Offer:
        with self.operation("send offer", "offer.send"):
            return self.offers_service.send(offer_id)

    def accept_offer(self, offer_id: str) -> Offer:
        with self.operation("accept offer", "offer.accept"):
            return self.offers_service.accept(offer_id, self.jobs)

    def decline_offer(self, offer_id: str) -> Offer:
        with self.operation("decline offer", "offer.decline"):
            return self.offers_service.decline(offer_id)

    def withdraw_offer(self, offer_id: str) -> Offer:
        with self.operation("withdraw offer", "offer.withdraw"):
            return self.offers_service.withdraw(offer_id)

    # -- notes and referrals ----------------------------------------------------------

    def add_note(self, candidate_id: str, text: str) -> Note:
        with self.operation("add note", "note.add"):
            return self.notes_service.add(candidate_id, text)

    def notes(self, candidate_id: str) -> list[Note]:
        self.candidates.get(candidate_id)
        return self.notes_service.for_candidate(candidate_id)

    def edit_note(self, note_id: str, text: str) -> Note:
        with self.operation("edit note", "note.edit"):
            return self.notes_service.edit(note_id, text)

    def delete_note(self, note_id: str) -> None:
        with self.operation("delete note", "note.delete"):
            self.notes_service.delete(note_id)

    def add_referral(self, candidate_id: str, referrer: str, job_id: str | None = None) -> Referral:
        with self.operation("add referral", "referral.add"):
            return self.referrals_service.add(candidate_id, referrer, job_id)

    def referrals(self, candidate_id: str | None = None) -> list[Referral]:
        return self.referrals_service.all(candidate_id)

    # -- search, outbox, undo ---------------------------------------------------------

    def search(self, text: str, include_forgotten: bool = False) -> list[Candidate]:
        found = [self.candidates.get(cid) for cid in self.search_index.search(text)]
        return [c for c in found if include_forgotten or not c.forgotten]

    def outbox(self, status: str | None = None) -> list[OutboxMessage]:
        return [
            OutboxMessage.from_row(row)
            for row in self.store.rows("outbox")
            if status is None or row["status"] == status
        ]

    def undo(self) -> str:
        with self.audited("undo"):
            label = self.undo_log.undo()
        self.rebuild_indexes()
        return label

    def history(self) -> list[dict]:
        return self.undo_log.history()
