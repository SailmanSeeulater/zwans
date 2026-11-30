"""`Fieldbook`: the one object the CLI, the importer, the jobs and the tests go through.

It owns the store, the event bus, the in-memory indexes and the services, wires them
together, and runs every change as one undoable operation. Each data file is a replica
(see `fieldbook.sync`): `replica` names it and `counter` counts its changes.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fieldbook.clock import Clock, system_clock, today
from fieldbook.config import Settings, load_settings
from fieldbook.errors import StoreError, SyncError
from fieldbook.events import Bus
from fieldbook.index import OpenFindingsIndex, SearchHit, SearchIndex
from fieldbook.models import Asset, Finding, Inspection, Inspector, Photo, Site, Template
from fieldbook.replica import check_replica
from fieldbook.services import schedule as planning
from fieldbook.services.assets import AssetService
from fieldbook.services.bulk import BulkService
from fieldbook.services.findings import FindingService
from fieldbook.services.inspections import InspectionService
from fieldbook.services.inspectors import InspectorService
from fieldbook.services.photos import PhotoService
from fieldbook.services.preferences import Preferences
from fieldbook.services.scoring import Scoring
from fieldbook.services.sites import SiteService
from fieldbook.services.tags import TagService
from fieldbook.services.templates import TemplateService
from fieldbook.services.undo import UndoLog
from fieldbook.store import Store


class Fieldbook:
    def __init__(
        self, store: Store, clock: Clock = system_clock, settings: Settings | None = None
    ) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings or Settings()
        self.bus = Bus()
        self.undo_log = UndoLog(store, clock, self.settings.undo_limit)
        self.preferences = Preferences(store)

        self.search_index = SearchIndex(store)
        self.findings_index = OpenFindingsIndex(store)
        self.scoring = Scoring(store)

        args = (store, self.bus, clock, self.settings)
        self.site_service = SiteService(*args)
        self.asset_service = AssetService(*args)
        self.template_service = TemplateService(*args)
        self.inspection_service = InspectionService(*args)
        self.finding_service = FindingService(*args)
        self.photo_service = PhotoService(*args)
        self.inspector_service = InspectorService(*args)
        self.tag_service = TagService(*args)
        self.bulk = BulkService(*args)

        self.scoring.attach(self.bus)
        self.search_index.attach(self.bus)
        self.findings_index.attach(self.bus)
        self.scoring.recompute_all()
        self.rebuild_indexes()

    @classmethod
    def memory(
        cls,
        clock: Clock = system_clock,
        settings: Settings | None = None,
        replica: str | None = None,
    ):
        return cls(Store.memory(replica), clock, settings)

    @classmethod
    def open(
        cls,
        path: str | Path,
        clock: Clock = system_clock,
        settings: Settings | None = None,
        replica: str | None = None,
    ):
        path = Path(path)
        if settings is None:
            settings = load_settings(path.with_name("fieldbook.toml"))
        return cls(Store.open(path, replica), clock, settings)

    @property
    def path(self) -> Path | None:
        return self.store.path

    @property
    def replica(self) -> str:
        return self.store.replica

    @property
    def counter(self) -> int:
        return self.store.counter

    def clone(self, path: str | Path, replica: str) -> "Fieldbook":
        """Write a copy of the synced data to `path` as a new replica, and open it."""
        check_replica(replica)
        if replica == self.replica:
            raise SyncError(f"A clone needs a replica id other than {self.replica}.")
        path = Path(path)
        if path.exists():
            raise StoreError(f"{path} already exists.")
        store = Store(path, replica)
        store.load_document({"format": "fieldbook", "version": 3, **self.store.sync_state(),
                             "replica": replica, "settings": {}, "undo": []})
        store.save()
        self.undo_log.clear()
        return Fieldbook(store, self.clock, self.settings)

    def after_sync(self) -> None:
        """Work the figures and indexes out again and forget the undo history."""
        self.undo_log.clear()
        self.scoring.recompute_all()
        self.rebuild_indexes()

    def save(self) -> Path:
        return self.store.save()

    def rebuild_indexes(self) -> None:
        self.search_index.rebuild()
        self.findings_index.rebuild()

    @contextmanager
    def operation(self, label: str) -> Iterator[None]:
        """Run a group of changes as one undo step; if anything fails, none of it sticks."""
        try:
            with self.undo_log.operation(label):
                yield
        except Exception:
            if not self.undo_log.busy:
                self.rebuild_indexes()
            raise

    # -- sites --------------------------------------------------------------------------

    def add_site(self, name: str, **details) -> Site:
        with self.operation("add site"):
            return self.site_service.create(name, **details)

    def site(self, site_id: str) -> Site:
        return self.site_service.get(site_id)

    def sites(self, region: str | None = None, tag: str | None = None) -> list[Site]:
        return self.site_service.all(region, tag)

    def update_site(self, site_id: str, **changes) -> Site:
        with self.operation("update site"):
            return self.site_service.update(site_id, **changes)

    def remove_site(self, site_id: str) -> None:
        with self.operation("remove site"):
            self.site_service.remove(site_id)

    # -- assets -------------------------------------------------------------------------

    def add_asset(self, site_id: str, name: str, **details) -> Asset:
        with self.operation("add asset"):
            return self.asset_service.create(site_id, name, **details)

    def asset(self, asset_id: str) -> Asset:
        return self.asset_service.get(asset_id)

    def assets(self, site_id: str | None = None, kind: str | None = None) -> list[Asset]:
        return self.asset_service.all(site_id, kind)

    def update_asset(self, asset_id: str, **changes) -> Asset:
        with self.operation("update asset"):
            return self.asset_service.update(asset_id, **changes)

    def remove_asset(self, asset_id: str) -> None:
        with self.operation("remove asset"):
            self.asset_service.remove(asset_id)

    # -- templates ----------------------------------------------------------------------

    def add_template(self, name: str, questions) -> Template:
        with self.operation("add template"):
            return self.template_service.create(name, questions)

    def template(self, template_id: str) -> Template:
        return self.template_service.get(template_id)

    def templates(self) -> list[Template]:
        return self.template_service.all()

    def rename_template(self, template_id: str, name: str) -> Template:
        with self.operation("rename template"):
            return self.template_service.rename(template_id, name)

    def add_question(self, template_id: str, question) -> Template:
        with self.operation("add question"):
            return self.template_service.add_question(template_id, question)

    def remove_template(self, template_id: str) -> None:
        with self.operation("remove template"):
            self.template_service.remove(template_id)

    # -- inspectors ---------------------------------------------------------------------

    def add_inspector(self, name: str, email: str = "") -> Inspector:
        with self.operation("add inspector"):
            return self.inspector_service.add(name, email)

    def inspector(self, inspector_id: str) -> Inspector:
        return self.inspector_service.get(inspector_id)

    def inspectors(self, active_only: bool = False) -> list[Inspector]:
        return self.inspector_service.all(active_only)

    def update_inspector(self, inspector_id: str, **changes) -> Inspector:
        with self.operation("update inspector"):
            return self.inspector_service.update(inspector_id, **changes)

    def deactivate_inspector(self, inspector_id: str) -> Inspector:
        with self.operation("deactivate inspector"):
            return self.inspector_service.set_active(inspector_id, False)

    def activate_inspector(self, inspector_id: str) -> Inspector:
        with self.operation("activate inspector"):
            return self.inspector_service.set_active(inspector_id, True)

    # -- inspections --------------------------------------------------------------------

    def schedule(self, site_id: str, template_id: str, **details) -> Inspection:
        with self.operation("schedule inspection"):
            return self.inspection_service.schedule(site_id, template_id, **details)

    def inspection(self, inspection_id: str) -> Inspection:
        return self.inspection_service.get(inspection_id)

    def inspections(self, **filters) -> list[Inspection]:
        return self.inspection_service.all(**filters)

    def answer(self, inspection_id: str, key: str, value) -> Inspection:
        return self.answer_all(inspection_id, {key: value})

    def answer_all(self, inspection_id: str, answers: dict) -> Inspection:
        with self.operation("answer"):
            self.inspection_service.answer(inspection_id, answers)
        return self.inspection(inspection_id)  # with its new score

    def complete_inspection(self, inspection_id: str, on: str | None = None) -> Inspection:
        with self.operation("complete inspection"):
            return self.inspection_service.complete(inspection_id, on)

    def reopen_inspection(self, inspection_id: str) -> Inspection:
        with self.operation("reopen inspection"):
            return self.inspection_service.reopen(inspection_id)

    def cancel_inspection(self, inspection_id: str) -> Inspection:
        with self.operation("cancel inspection"):
            return self.inspection_service.cancel(inspection_id)

    def assign(self, inspection_id: str, inspector_id: str | None) -> Inspection:
        with self.operation("assign inspection"):
            return self.inspection_service.assign(inspection_id, inspector_id)

    def reschedule(self, inspection_id: str, scheduled: str | None) -> Inspection:
        with self.operation("reschedule inspection"):
            return self.inspection_service.reschedule(inspection_id, scheduled)

    def remove_inspection(self, inspection_id: str) -> None:
        with self.operation("remove inspection"):
            self.inspection_service.remove(inspection_id)

    # -- findings -----------------------------------------------------------------------

    def add_finding(self, inspection_id: str, title: str, **details) -> Finding:
        with self.operation("add finding"):
            return self.finding_service.add(inspection_id, title, **details)

    def finding(self, finding_id: str) -> Finding:
        return self.finding_service.get(finding_id)

    def findings(self, **filters) -> list[Finding]:
        return self.finding_service.all(**filters)

    def open_findings(self, site_id: str | None = None, severity: str | None = None):
        return self.findings_index.ids(site_id, severity)

    def update_finding(self, finding_id: str, **changes) -> Finding:
        with self.operation("update finding"):
            return self.finding_service.update(finding_id, **changes)

    def close_finding(self, finding_id: str, on: str | None = None) -> Finding:
        with self.operation("close finding"):
            return self.finding_service.close(finding_id, on)

    def reopen_finding(self, finding_id: str) -> Finding:
        with self.operation("reopen finding"):
            return self.finding_service.reopen(finding_id)

    def remove_finding(self, finding_id: str) -> None:
        with self.operation("remove finding"):
            self.finding_service.remove(finding_id)

    # -- photos -------------------------------------------------------------------------

    def attach_photo(self, finding_id: str, filename: str, **details) -> Photo:
        with self.operation("attach photo"):
            return self.photo_service.attach(finding_id, filename, **details)

    def photo(self, photo_id: str) -> Photo:
        return self.photo_service.get(photo_id)

    def photos(self, finding_id: str) -> list[Photo]:
        return self.photo_service.for_finding(finding_id)

    def caption_photo(self, photo_id: str, caption: str) -> Photo:
        with self.operation("caption photo"):
            return self.photo_service.caption(photo_id, caption)

    def remove_photo(self, photo_id: str) -> None:
        with self.operation("remove photo"):
            self.photo_service.remove(photo_id)

    # -- tags and bulk changes ------------------------------------------------------------

    def tag(self, record_id: str, *tags: str) -> list[str]:
        with self.operation("tag"):
            return self.tag_service.tag(record_id, tags)

    def untag(self, record_id: str, *tags: str) -> list[str]:
        with self.operation("untag"):
            return self.tag_service.untag(record_id, tags)

    def tagged(self, tag: str) -> list[str]:
        return self.tag_service.tagged(tag)

    def tag_counts(self) -> dict[str, int]:
        return self.tag_service.counts()

    def retag(self, record_ids, add=(), remove=()) -> list[str]:
        with self.operation("retag"):
            return self.bulk.retag(record_ids, add, remove)

    def close_findings(self, **filters) -> list[str]:
        with self.operation("close findings"):
            return self.bulk.close_findings(**filters)

    # -- search, schedule, settings, undo -----------------------------------------------

    def search(self, text: str, kinds: tuple[str, ...] | None = None) -> list[SearchHit]:
        if kinds is None:
            return self.search_index.search(text)
        return self.search_index.search(text, kinds)

    def due(self, on: str | None = None, **filters) -> list[planning.DueItem]:
        return planning.due(self.store, on or today(self.clock), **filters)

    def overdue(self, on: str | None = None) -> list[planning.DueItem]:
        grace = self.settings.overdue_grace_days
        return planning.overdue(self.store, on or today(self.clock), grace)

    def setting(self, key: str):
        return self.preferences.get(key)

    def set_setting(self, key: str, value) -> None:
        self.preferences.set(key, value)

    def undo(self) -> str:
        label = self.undo_log.undo()
        self.rebuild_indexes()
        return label

    def history(self) -> list[dict]:
        return self.undo_log.history()
