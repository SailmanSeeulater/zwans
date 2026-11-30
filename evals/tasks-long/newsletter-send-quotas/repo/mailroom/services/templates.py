"""Templates: a subject and a body with placeholders, reused by campaigns and autoresponders."""

from mailroom import ids, render
from mailroom.errors import Invalid, NotFound
from mailroom.models import Template
from mailroom.services.base import Service

SAMPLE = {
    "name": "Ada",
    "email": "ada@example.com",
    "field": {"city": "London"},
    "list": "Newsletter",
    "unsubscribe_url": "https://mail.example/u/sample",
}


class TemplateService(Service):
    def __init__(self, *args, accounts) -> None:
        super().__init__(*args)
        self.accounts = accounts

    def create(self, account_id: str, name: str, subject: str, body: str) -> Template:
        self.accounts.get(account_id)
        if not subject.strip():
            raise Invalid("A template needs a subject.")
        template = Template(
            id=ids.next_id(self.store, "templates"),
            account_id=account_id,
            name=name.strip() or subject.strip(),
            subject=subject,
            body=body,
            created_at=self.clock(),
        )
        self.store.put("templates", template.to_row())
        return template

    def get(self, template_id: str) -> Template:
        row = self.store.get("templates", template_id)
        if row is None:
            raise NotFound("template", template_id)
        return Template.from_row(row)

    def for_account(self, account_id: str) -> list[Template]:
        return [
            Template.from_row(row) for row in self.store.find("templates", account_id=account_id)
        ]

    def update(self, template_id: str, subject: str | None = None, body: str | None = None):
        template = self.get(template_id)
        if subject is not None:
            template.subject = subject
        if body is not None:
            template.body = body
        self.store.put("templates", template.to_row())
        return template

    def preview(self, template_id: str) -> tuple[str, str]:
        template = self.get(template_id)
        return render.render(template.subject, SAMPLE), render.render(template.body, SAMPLE)
