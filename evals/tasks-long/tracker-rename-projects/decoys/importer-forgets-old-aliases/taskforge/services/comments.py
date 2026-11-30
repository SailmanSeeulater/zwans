"""Comments on issues. Whoever comments starts watching the issue."""

from taskforge import ids
from taskforge.errors import InvalidValue, NotFound
from taskforge.models import Comment
from taskforge.payloads import comment_payload
from taskforge.services.base import Service
from taskforge.services.issues import IssueService


class CommentService(Service):
    def __init__(self, *args, issues: IssueService) -> None:
        super().__init__(*args)
        self.issues = issues

    def add(self, issue_id: str, body: str, author: str = "") -> Comment:
        issue = self.issues.get(issue_id)
        body = body.strip()
        if not body:
            raise InvalidValue("A comment can't be empty.")
        comment = Comment(
            id=ids.next_id(self.store, "comments"),
            issue_id=issue.id,
            body=body,
            author=author.strip(),
            created_at=self.clock(),
        )
        self.store.put("comments", comment.to_row())
        if comment.author:
            self.issues.watch(issue.id, comment.author)
        self.emit("comment.added", comment_payload(comment, issue), issue.workspace, issue.id)
        return comment

    def get(self, comment_id: str) -> Comment:
        row = self.store.get("comments", comment_id)
        if row is None:
            raise NotFound("comment", comment_id)
        return Comment.from_row(row)

    def for_issue(self, issue_id: str) -> list[Comment]:
        issue = self.issues.get(issue_id)
        rows = self.store.find("comments", issue_id=issue.id)
        return [Comment.from_row(row) for row in rows]
