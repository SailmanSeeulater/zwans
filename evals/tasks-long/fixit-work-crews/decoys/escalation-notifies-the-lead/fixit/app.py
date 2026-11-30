"""`Fixit`: the one object the CLI, the importer, the jobs and the tests go through.

It owns the store, the event bus, the in-memory indexes and the services, wires them
together, and runs every change as one undoable operation.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fixit import query as queries
from fixit.clock import Clock, system_clock
from fixit.config import Settings, load_settings
from fixit.events import Bus
from fixit.index import AssignmentIndex, SearchIndex
from fixit.models import (
    Building,
    LogEntry,
    Notice,
    OutboxMessage,
    PartUse,
    Resident,
    Subscription,
    Technician,
    Unit,
    Vendor,
    Visit,
    WorkOrder,
)
from fixit.services import sla
from fixit.services.buildings import BuildingService
from fixit.services.notices import NoticeService
from fixit.services.orderlog import OrderLog
from fixit.services.orders import OrderService
from fixit.services.parts import PartService
from fixit.services.residents import ResidentService
from fixit.services.scheduler import Scheduler
from fixit.services.technicians import TechnicianService
from fixit.services.undo import UndoLog
from fixit.services.vendors import VendorService
from fixit.services.webhooks import WebhookService
from fixit.store import Store


def _has_status(order: WorkOrder, status: str) -> bool:
    if status == "open":
        return order.is_open
    if status == "closed":
        return not order.is_open
    return order.status == status


class Fixit:
    def __init__(
        self, store: Store, clock: Clock = system_clock, settings: Settings | None = None
    ) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings or Settings()
        self.bus = Bus()
        self.undo_log = UndoLog(store, clock, self.settings.undo_limit)
        self.log = OrderLog(store, clock)
        self.notice_service = NoticeService(store, clock)

        self.search_index = SearchIndex(store)
        self.assignments = AssignmentIndex(store)

        args = (store, self.bus, clock, self.settings)
        self.buildings = BuildingService(*args)
        self.residents = ResidentService(*args)
        self.technicians = TechnicianService(*args)
        self.vendors = VendorService(*args)
        self.scheduler = Scheduler(*args, technicians=self.technicians, log=self.log)
        self.orders = OrderService(
            *args, technicians=self.technicians, scheduler=self.scheduler, log=self.log
        )
        self.parts = PartService(*args, log=self.log)
        self.webhooks = WebhookService(*args)

        self.search_index.attach(self.bus)
        self.assignments.attach(self.bus)
        self.webhooks.attach()
        self.rebuild_indexes()

    @classmethod
    def memory(cls, clock: Clock = system_clock, settings: Settings | None = None) -> "Fixit":
        return cls(Store.memory(), clock, settings)

    @classmethod
    def open(
        cls, path: str | Path, clock: Clock = system_clock, settings: Settings | None = None
    ) -> "Fixit":
        path = Path(path)
        if settings is None:
            settings = load_settings(path.with_name("fixit.toml"))
        return cls(Store.open(path), clock, settings)

    def save(self) -> Path:
        return self.store.save()

    def rebuild_indexes(self) -> None:
        self.search_index.rebuild()
        self.assignments.rebuild()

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

    # -- buildings, units, residents, vendors --------------------------------------------

    def add_building(self, name: str, address: str = "", manager: str = "") -> Building:
        with self.operation("add building"):
            return self.buildings.create(name, address, manager)

    def building(self, building_id: str) -> Building:
        return self.buildings.get(building_id)

    def list_buildings(self) -> list[Building]:
        return self.buildings.all()

    def update_building(self, building_id: str, **changes) -> Building:
        with self.operation("update building"):
            return self.buildings.update(building_id, **changes)

    def add_unit(self, building_id: str, label: str, floor: int | None = None) -> Unit:
        with self.operation("add unit"):
            return self.buildings.add_unit(building_id, label, floor)

    def unit(self, unit_id: str) -> Unit:
        return self.buildings.unit(unit_id)

    def units(self, building_id: str | None = None) -> list[Unit]:
        return self.buildings.units(building_id)

    def add_resident(self, unit_id: str, name: str, email: str = "", phone: str = "") -> Resident:
        with self.operation("add resident"):
            return self.residents.create(unit_id, name, email, phone)

    def resident(self, resident_id: str) -> Resident:
        return self.residents.get(resident_id)

    def add_vendor(self, name: str, categories=(), email: str = "") -> Vendor:
        with self.operation("add vendor"):
            return self.vendors.create(name, categories, email)

    def vendor(self, vendor_id: str) -> Vendor:
        return self.vendors.get(vendor_id)

    # -- technicians ------------------------------------------------------------------

    def add_technician(
        self, name: str, email: str = "", phone: str = "", skills=(), hours=None
    ) -> Technician:
        with self.operation("add technician"):
            return self.technicians.create(name, email, phone, skills, hours)

    def technician(self, technician_id: str) -> Technician:
        return self.technicians.get(technician_id)

    def list_technicians(self, include_inactive: bool = False) -> list[Technician]:
        return self.technicians.all(include_inactive)

    def update_technician(self, technician_id: str, **changes) -> Technician:
        with self.operation("update technician"):
            return self.technicians.update(technician_id, **changes)

    def deactivate_technician(self, technician_id: str) -> Technician:
        with self.operation("deactivate technician"):
            self.technicians.get(technician_id)
            self.orders.release_technician(technician_id)
            return self.technicians.deactivate(technician_id)

    def reactivate_technician(self, technician_id: str) -> Technician:
        with self.operation("reactivate technician"):
            return self.technicians.reactivate(technician_id)

    def technician_orders(self, technician_id: str, open_only: bool = True) -> list[WorkOrder]:
        self.technicians.get(technician_id)
        orders = [self.orders.get(oid) for oid in self.assignments.orders_of(technician_id)]
        return [order for order in orders if order.is_open or not open_only]

    # -- orders -----------------------------------------------------------------------

    def create_order(self, unit_id: str, title: str, **details) -> WorkOrder:
        with self.operation("create order"):
            return self.orders.create(unit_id, title, **details)

    def order(self, order_id: str) -> WorkOrder:
        return self.orders.get(order_id)

    def list_orders(self, **filters) -> list[WorkOrder]:
        return self.orders.all(**filters)

    def update_order(self, order_id: str, **changes) -> WorkOrder:
        with self.operation("update order"):
            return self.orders.update(order_id, **changes)

    def assign(self, order_id: str, technician_id: str) -> WorkOrder:
        with self.operation("assign"):
            return self.orders.assign(order_id, technician_id)

    def unassign(self, order_id: str) -> WorkOrder:
        with self.operation("unassign"):
            return self.orders.unassign(order_id)

    def set_crew(self, order_id: str, technician_ids) -> WorkOrder:
        with self.operation("set crew"):
            return self.orders.set_crew(order_id, technician_ids)

    def add_to_crew(self, order_id: str, technician_id: str) -> WorkOrder:
        with self.operation("add to crew"):
            return self.orders.add_to_crew(order_id, technician_id)

    def remove_from_crew(self, order_id: str, technician_id: str) -> WorkOrder:
        with self.operation("remove from crew"):
            return self.orders.remove_from_crew(order_id, technician_id)

    def set_lead(self, order_id: str, technician_id: str) -> WorkOrder:
        with self.operation("set lead"):
            return self.orders.set_lead(order_id, technician_id)

    def start_order(self, order_id: str) -> WorkOrder:
        with self.operation("start order"):
            return self.orders.start(order_id)

    def hold_order(self, order_id: str) -> WorkOrder:
        with self.operation("hold order"):
            return self.orders.hold(order_id)

    def resume_order(self, order_id: str) -> WorkOrder:
        with self.operation("resume order"):
            return self.orders.resume(order_id)

    def complete_order(self, order_id: str) -> WorkOrder:
        with self.operation("complete order"):
            return self.orders.complete(order_id)

    def cancel_order(self, order_id: str) -> WorkOrder:
        with self.operation("cancel order"):
            return self.orders.cancel(order_id)

    def send_to_vendor(self, order_id: str, vendor_id: str) -> WorkOrder:
        with self.operation("send to vendor"):
            return self.orders.send_to_vendor(order_id, vendor_id)

    def add_order_note(self, order_id: str, text: str, author: str = "") -> None:
        with self.operation("add note"):
            self.orders.add_note(order_id, text, author)

    def order_log(self, order_id: str) -> list[LogEntry]:
        self.orders.get(order_id)
        return self.log.entries(order_id)

    def search(self, text: str) -> list[WorkOrder]:
        return [self.orders.get(oid) for oid in self.search_index.search(text)]

    def find_orders(self, text: str) -> list[WorkOrder]:
        query = queries.parse(text)
        candidates = None
        if query.text:
            candidates = set(self.search_index.search(query.text))
        assignees = query.values("assignee")
        if assignees:
            matched: set[str] = set()
            for value in assignees:
                if value == "none":
                    matched |= set(self.assignments.unassigned())
                else:
                    matched |= set(self.assignments.orders_of(value))
            candidates = matched if candidates is None else candidates & matched
        orders = [
            order
            for order in self.orders.all()
            if candidates is None or order.id in candidates
        ]
        now = self.clock() if query.values("overdue") else ""
        return [order for order in orders if self._matches(order, query, now)]

    def _matches(self, order: WorkOrder, query: queries.Query, now: str) -> bool:
        statuses = query.values("status")
        if statuses and not any(_has_status(order, status) for status in statuses):
            return False
        for name, value in (
            ("priority", order.priority),
            ("category", order.category),
            ("building", order.building_id),
            ("unit", order.unit_id),
        ):
            wanted = query.values(name)
            if wanted and value not in wanted:
                return False
        overdue = query.values("overdue")
        if overdue and (sla.is_overdue(order, now) != ("yes" in overdue)):
            return False
        return True

    # -- visits and parts -------------------------------------------------------------

    def schedule_visit(self, order_id: str, start: str, minutes: int = 60) -> Visit:
        with self.operation("schedule visit"):
            return self.scheduler.book(order_id, start, minutes)

    def reschedule_visit(self, visit_id: str, start: str, minutes: int | None = None) -> Visit:
        with self.operation("reschedule visit"):
            return self.scheduler.reschedule(visit_id, start, minutes)

    def complete_visit(self, visit_id: str, worked: int | None = None) -> Visit:
        with self.operation("complete visit"):
            return self.scheduler.complete(visit_id, worked)

    def cancel_visit(self, visit_id: str) -> Visit:
        with self.operation("cancel visit"):
            return self.scheduler.cancel(visit_id)

    def visit(self, visit_id: str) -> Visit:
        return self.scheduler.get(visit_id)

    def visits(self, **filters) -> list[Visit]:
        return self.scheduler.visits(**filters)

    def use_part(
        self, order_id: str, part: str, quantity: int = 1, technician_id: str | None = None
    ) -> PartUse:
        with self.operation("use part"):
            return self.parts.use(order_id, part, quantity, technician_id)

    def parts_used(self, order_id: str) -> list[PartUse]:
        return self.parts.for_order(order_id)

    # -- notices, webhooks ------------------------------------------------------------

    def notices(self, to: str | None = None, kind: str | None = None) -> list[Notice]:
        return self.notice_service.all(to, kind)

    def subscribe(self, url: str, events, technician_id: str | None = None) -> Subscription:
        with self.operation("subscribe"):
            return self.webhooks.subscribe(url, events, technician_id)

    def unsubscribe(self, subscription_id: str) -> None:
        with self.operation("unsubscribe"):
            self.webhooks.unsubscribe(subscription_id)

    def subscriptions(self) -> list[Subscription]:
        return self.webhooks.all()

    def outbox(self, status: str | None = None) -> list[OutboxMessage]:
        return self.webhooks.outbox(status)

    # -- undo -------------------------------------------------------------------------

    def undo(self) -> str:
        label = self.undo_log.undo()
        self.rebuild_indexes()
        return label

    def history(self) -> list[dict]:
        return self.undo_log.history()
