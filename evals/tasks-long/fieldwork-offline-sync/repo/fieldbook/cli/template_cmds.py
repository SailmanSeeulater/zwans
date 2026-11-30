"""`fieldbook template ...` and `fieldbook inspector ...`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import show
from fieldbook.reports.tables import render_table


def register(commands) -> None:
    template = commands.add_parser("template", help="inspection templates").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )
    add = template.add_parser("add", help="add a template")
    add.add_argument("name")
    add.add_argument("--question", action="append", default=[], help='"key: text"')
    add.set_defaults(run=add_template, writes=True)
    template.add_parser("list", help="list templates").set_defaults(run=list_templates)
    view = template.add_parser("show", help="show a template's questions")
    view.add_argument("template", type=types.template_id)
    view.set_defaults(run=show_template)

    inspector = commands.add_parser("inspector", help="inspectors").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )
    add = inspector.add_parser("add", help="add an inspector")
    add.add_argument("name")
    add.add_argument("--email", default="")
    add.set_defaults(run=add_inspector, writes=True)
    listing = inspector.add_parser("list", help="list inspectors")
    listing.add_argument("--active", action="store_true")
    listing.set_defaults(run=list_inspectors)
    for action, run in (("deactivate", deactivate), ("activate", activate)):
        command = inspector.add_parser(action, help=f"{action} an inspector")
        command.add_argument("inspector", type=types.inspector_id)
        command.set_defaults(run=run, writes=True)


def add_template(fb, args) -> int:
    template = fb.add_template(args.name, args.question)
    show(args, template, f"Added template {template.id}: {template.name} "
                         f"({len(template.questions)} questions)")
    return 0


def list_templates(fb, args) -> int:
    templates = fb.templates()
    rows = [[t.id, t.name, len(t.questions)] for t in templates]
    show(args, templates, render_table(["id", "name", "questions"], rows))
    return 0


def show_template(fb, args) -> int:
    template = fb.template(args.template)
    rows = [[q.key, q.kind, q.text] for q in template.questions]
    text = f"{template.id} {template.name}\n" + render_table(["key", "kind", "text"], rows)
    show(args, template, text)
    return 0


def add_inspector(fb, args) -> int:
    inspector = fb.add_inspector(args.name, args.email)
    show(args, inspector, f"Added inspector {inspector.id}: {inspector.name}")
    return 0


def list_inspectors(fb, args) -> int:
    inspectors = fb.inspectors(active_only=args.active)
    rows = [[i.id, i.name, i.email, "yes" if i.active else "no"] for i in inspectors]
    show(args, inspectors, render_table(["id", "name", "email", "active"], rows))
    return 0


def deactivate(fb, args) -> int:
    inspector = fb.deactivate_inspector(args.inspector)
    show(args, inspector, f"{inspector.name} is no longer active.")
    return 0


def activate(fb, args) -> int:
    inspector = fb.activate_inspector(args.inspector)
    show(args, inspector, f"{inspector.name} is active again.")
    return 0
