"""`hirelane interview ...` and `hirelane scorecard ...`."""

from hirelane.cli.output import emit_json, interview_line, say
from hirelane.stages import INTERVIEW_KINDS, RECOMMENDATIONS


def register(commands) -> None:
    interview = commands.add_parser("interview", help="interviews")
    sub = interview.add_subparsers(dest="interview_command", required=True, metavar="ACTION")

    schedule = sub.add_parser("schedule", help="schedule an interview")
    schedule.add_argument("application_id")
    schedule.add_argument("at", help="like 2026-03-05T14:00:00Z or '2026-03-05 14:00'")
    schedule.add_argument("--interviewer", required=True)
    schedule.add_argument("--kind", choices=INTERVIEW_KINDS, default="onsite")
    schedule.add_argument("--duration", type=int, default=60, help="minutes")
    schedule.set_defaults(handler=schedule_interview)

    reschedule = sub.add_parser("reschedule", help="move an interview")
    reschedule.add_argument("interview_id")
    reschedule.add_argument("at")
    reschedule.set_defaults(handler=reschedule_interview)

    cancel = sub.add_parser("cancel", help="cancel an interview")
    cancel.add_argument("interview_id")
    cancel.set_defaults(handler=cancel_interview)

    done = sub.add_parser("done", help="mark an interview as held")
    done.add_argument("interview_id")
    done.set_defaults(handler=complete_interview)

    listing = sub.add_parser("list", help="list interviews")
    listing.add_argument("--interviewer")
    listing.add_argument("--application")
    listing.set_defaults(handler=list_interviews)

    scorecard = commands.add_parser("scorecard", help="scorecards")
    cards = scorecard.add_subparsers(dest="scorecard_command", required=True, metavar="ACTION")
    submit = cards.add_parser("submit", help="file a scorecard")
    submit.add_argument("interview_id")
    submit.add_argument("--rating", type=int, required=True)
    submit.add_argument("--recommendation", choices=RECOMMENDATIONS, required=True)
    submit.add_argument("--interviewer", default="")
    submit.add_argument("--comments", default="")
    submit.set_defaults(handler=submit_scorecard)
    merge = cards.add_parser("merge", help="merge a duplicate scorecard into another")
    merge.add_argument("keep_id")
    merge.add_argument("other_id")
    merge.set_defaults(handler=merge_scorecards)
    listing = cards.add_parser("list", help="list scorecards")
    listing.add_argument("--interview")
    listing.set_defaults(handler=list_scorecards)


def schedule_interview(hl, args) -> bool:
    interview = hl.schedule_interview(
        args.application_id,
        args.at,
        args.interviewer,
        kind=args.kind,
        duration=args.duration,
    )
    say(f"Added {interview.id} at {interview.at}")
    return True


def reschedule_interview(hl, args) -> bool:
    interview = hl.reschedule_interview(args.interview_id, args.at)
    say(f"{interview.id} is now at {interview.at}")
    return True


def cancel_interview(hl, args) -> bool:
    interview = hl.cancel_interview(args.interview_id)
    say(f"Cancelled {interview.id}")
    return True


def complete_interview(hl, args) -> bool:
    interview = hl.complete_interview(args.interview_id)
    say(f"{interview.id} is done")
    return True


def list_interviews(hl, args) -> bool:
    interviews = hl.interviews(args.application, args.interviewer)
    if args.json:
        emit_json([interview.to_dict() for interview in interviews])
    else:
        say(*(interview_line(interview) for interview in interviews))
    return False


def submit_scorecard(hl, args) -> bool:
    card = hl.submit_scorecard(
        args.interview_id, args.interviewer, args.rating, args.recommendation, args.comments
    )
    say(f"Added {card.id}")
    return True


def merge_scorecards(hl, args) -> bool:
    card = hl.merge_scorecards(args.keep_id, args.other_id)
    say(f"Merged {args.other_id} into {card.id}")
    return True


def list_scorecards(hl, args) -> bool:
    cards = hl.scorecards(args.interview)
    if args.json:
        emit_json([card.to_dict() for card in cards])
    else:
        say(
            *(
                f"{card.id:<5} {card.interview_id:<5} {card.interviewer:<12} {card.rating}/4 "
                f"{card.recommendation}"
                for card in cards
            )
        )
    return False
