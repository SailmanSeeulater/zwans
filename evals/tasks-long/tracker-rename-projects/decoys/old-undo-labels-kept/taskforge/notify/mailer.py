"""Notification emails, queued in the `mail` table in the same step as the change.

Who gets what:
  issue.created       the assignee and the reporter
  issue.assigned      the new assignee
  issue.transitioned  everyone watching the issue
  comment.added       everyone watching the issue except the comment's author
  milestone.closed    the workspace lead

Nobody gets a mail for an issue in an archived workspace. `taskforge mail --send DIR` writes
the queued mails out as .eml files (a stand-in for an SMTP relay).
"""

from email.message import EmailMessage
from pathlib import Path

from taskforge import ids
from taskforge.clock import Clock
from taskforge.config import Settings
from taskforge.events import Bus, Event
from taskforge.models import Mail
from taskforge.notify.templates import TEMPLATES, render
from taskforge.store import Store


class Mailer:
    def __init__(self, store: Store, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings

    def attach(self, bus: Bus) -> None:
        for name in TEMPLATES:
            bus.subscribe(name, self.on_event)

    def recipients(self, event: Event) -> list[str]:
        workspace = self.store.get("workspaces", event.project) if event.project else None
        if workspace is None or workspace["archived"]:
            return []
        if event.name == "milestone.closed":
            return [workspace["lead"]] if workspace["lead"] else []
        issue = event.payload["issue"]
        row = self.store.get("issues", issue["id"]) or {}
        if event.name == "issue.created":
            people = [issue["assignee"], issue["reporter"]]
        elif event.name == "issue.assigned":
            people = [issue["assignee"]]
        elif event.name == "comment.added":
            author = event.payload["comment"]["author"]
            people = [name for name in row.get("watchers", []) if name != author]
        else:
            people = list(row.get("watchers", []))
        return sorted({person for person in people if person})

    def values(self, event: Event) -> dict:
        workspace = self.store.get("workspaces", event.project or "") or {}
        values = {"workspace": event.project, "workspace_name": workspace.get("name", event.project)}
        if "issue" in event.payload:
            issue = event.payload["issue"]
            values.update(
                issue=issue["id"],
                title=issue["title"],
                type=issue["type"],
                priority=issue["priority"],
                assignee=issue["assignee"] or "nobody",
                reporter=issue["reporter"] or "nobody",
                url=self.settings.issue_url(issue["id"]),
            )
        if event.name == "issue.transitioned":
            values.update(before=event.payload["from"], after=event.payload["to"])
        if event.name == "comment.added":
            comment = event.payload["comment"]
            values.update(author=comment["author"] or "Someone", body=comment["body"])
        if event.name == "milestone.closed":
            milestone = event.payload["milestone"]
            rows = self.store.find("issues", milestone_id=milestone["id"])
            done = sum(1 for row in rows if row["status"] == "done")
            values.update(milestone=milestone["name"], done=done, total=len(rows))
        return values

    def on_event(self, event: Event) -> None:
        people = self.recipients(event)
        if not people:
            return
        subject, body = render(event.name, self.values(event))
        for person in people:
            self.queue(person, subject, body)

    def queue(self, to: str, subject: str, body: str) -> Mail:
        mail = Mail(
            id=ids.next_id(self.store, "mail"),
            to=to,
            subject=subject,
            body=body,
            created_at=self.clock(),
        )
        self.store.put("mail", mail.to_row())
        return mail

    def queued(self, unsent_only: bool = True) -> list[Mail]:
        mails = [Mail.from_row(row) for row in self.store.rows("mail")]
        return [m for m in mails if m.sent_at is None or not unsent_only]

    def send_to_folder(self, folder: Path, domain: str = "tracker.example") -> int:
        folder.mkdir(parents=True, exist_ok=True)
        sent = 0
        for mail in self.queued():
            message = EmailMessage()
            message["From"] = f"taskforge@{domain}"
            message["To"] = mail.to if "@" in mail.to else f"{mail.to}@{domain}"
            message["Subject"] = mail.subject
            message.set_content(mail.body)
            (folder / f"{mail.id}.eml").write_bytes(bytes(message))
            mail.sent_at = self.clock()
            self.store.put("mail", mail.to_row())
            sent += 1
        return sent
