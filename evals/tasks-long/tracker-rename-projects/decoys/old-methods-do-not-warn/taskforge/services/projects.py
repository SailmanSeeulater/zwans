"""Workspaces: create, look up, change, archive, and hand out issue numbers."""

from taskforge import ids
from taskforge.errors import Conflict, InvalidValue, NotFound
from taskforge.models import Workspace
from taskforge.payloads import workspace_payload, with_changes
from taskforge.services.base import Service

EDITABLE = ("name", "description", "lead")


class WorkspaceService(Service):
    def create(self, key: str, name: str, description: str = "", lead: str = "") -> Workspace:
        key = ids.check_key(key)
        if self.store.has("workspaces", key):
            raise Conflict(f"Workspace {key} already exists.")
        name = name.strip()
        if not name:
            raise InvalidValue("A workspace needs a name.")
        now = self.clock()
        workspace = Workspace(
            key=key,
            name=name,
            description=description.strip(),
            lead=lead.strip(),
            created_at=now,
            updated_at=now,
        )
        self.store.put("workspaces", workspace.to_row())
        self.emit("workspace.created", workspace_payload(workspace), key)
        return workspace

    def get(self, key: str) -> Workspace:
        row = self.store.get("workspaces", ids.normalize_key(key))
        if row is None:
            raise NotFound("workspace", key)
        return Workspace.from_row(row)

    def exists(self, key: str) -> bool:
        return self.store.has("workspaces", ids.normalize_key(key))

    def all(self, include_archived: bool = False) -> list[Workspace]:
        workspaces = [Workspace.from_row(row) for row in self.store.rows("workspaces")]
        return [p for p in workspaces if include_archived or not p.archived]

    def open_workspace(self, key: str) -> Workspace:
        """The workspace, which must not be archived (new issues and milestones need that)."""
        workspace = self.get(key)
        if workspace.archived:
            raise InvalidValue(f"Workspace {workspace.key} is archived.")
        return workspace

    def update(self, key: str, **changes) -> Workspace:
        workspace = self.get(key)
        unknown = sorted(set(changes) - set(EDITABLE))
        if unknown:
            raise InvalidValue(f"Can't change {unknown[0]!r} of a workspace.")
        changed = []
        for name, value in changes.items():
            if value is None:
                continue
            value = str(value).strip()
            if name == "name" and not value:
                raise InvalidValue("A workspace needs a name.")
            if getattr(workspace, name) != value:
                setattr(workspace, name, value)
                changed.append(name)
        if changed:
            workspace.updated_at = self.clock()
            self.store.put("workspaces", workspace.to_row())
            self.emit("workspace.updated", with_changes(workspace_payload(workspace), changed), key)
        return workspace

    def set_archived(self, key: str, archived: bool) -> Workspace:
        workspace = self.get(key)
        if workspace.archived == archived:
            return workspace
        workspace.archived = archived
        workspace.updated_at = self.clock()
        self.store.put("workspaces", workspace.to_row())
        if archived:
            self.emit("workspace.archived", workspace_payload(workspace), workspace.key)
        else:
            payload = with_changes(workspace_payload(workspace), ["archived"])
            self.emit("workspace.updated", payload, workspace.key)
        return workspace

    def allocate_number(self, key: str) -> int:
        workspace = self.get(key)
        number = workspace.next_number
        workspace.next_number += 1
        self.store.put("workspaces", workspace.to_row())
        return number
