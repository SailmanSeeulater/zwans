"""Projects: create, look up, change, archive, and hand out issue numbers."""

from taskforge import ids
from taskforge.errors import Conflict, InvalidValue, NotFound
from taskforge.models import Project
from taskforge.payloads import project_payload, with_changes
from taskforge.services.base import Service

EDITABLE = ("name", "description", "lead")


class ProjectService(Service):
    def create(self, key: str, name: str, description: str = "", lead: str = "") -> Project:
        key = ids.check_key(key)
        if self.store.has("projects", key):
            raise Conflict(f"Project {key} already exists.")
        name = name.strip()
        if not name:
            raise InvalidValue("A project needs a name.")
        now = self.clock()
        project = Project(
            key=key,
            name=name,
            description=description.strip(),
            lead=lead.strip(),
            created_at=now,
            updated_at=now,
        )
        self.store.put("projects", project.to_row())
        self.emit("project.created", project_payload(project), project=key)
        return project

    def get(self, key: str) -> Project:
        row = self.store.get("projects", ids.normalize_key(key))
        if row is None:
            raise NotFound("project", key)
        return Project.from_row(row)

    def exists(self, key: str) -> bool:
        return self.store.has("projects", ids.normalize_key(key))

    def all(self, include_archived: bool = False) -> list[Project]:
        projects = [Project.from_row(row) for row in self.store.rows("projects")]
        return [p for p in projects if include_archived or not p.archived]

    def open_project(self, key: str) -> Project:
        """The project, which must not be archived (new issues and milestones need that)."""
        project = self.get(key)
        if project.archived:
            raise InvalidValue(f"Project {project.key} is archived.")
        return project

    def update(self, key: str, **changes) -> Project:
        project = self.get(key)
        unknown = sorted(set(changes) - set(EDITABLE))
        if unknown:
            raise InvalidValue(f"Can't change {unknown[0]!r} of a project.")
        changed = []
        for name, value in changes.items():
            if value is None:
                continue
            value = str(value).strip()
            if name == "name" and not value:
                raise InvalidValue("A project needs a name.")
            if getattr(project, name) != value:
                setattr(project, name, value)
                changed.append(name)
        if changed:
            project.updated_at = self.clock()
            self.store.put("projects", project.to_row())
            self.emit("project.updated", with_changes(project_payload(project), changed), key)
        return project

    def set_archived(self, key: str, archived: bool) -> Project:
        project = self.get(key)
        if project.archived == archived:
            return project
        project.archived = archived
        project.updated_at = self.clock()
        self.store.put("projects", project.to_row())
        if archived:
            self.emit("project.archived", project_payload(project), project.key)
        else:
            payload = with_changes(project_payload(project), ["archived"])
            self.emit("project.updated", payload, project.key)
        return project

    def allocate_number(self, key: str) -> int:
        project = self.get(key)
        number = project.next_number
        project.next_number += 1
        self.store.put("projects", project.to_row())
        return number
