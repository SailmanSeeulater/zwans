"""The hiring pipeline.

An application starts in `applied` and moves forward through `screen`, `interview` and
`offer`; it can also be moved back to an earlier open stage. `hired`, `rejected` and
`withdrawn` end it: `hired` only through an accepted offer, `rejected` through `reject`
(or the stale-application job), `withdrawn` when the candidate pulls out.
"""

from hirelane.errors import InvalidMove

OPEN_STAGES = ("applied", "screen", "interview", "offer")
CLOSED_STAGES = ("hired", "rejected", "withdrawn")
STAGES = OPEN_STAGES + CLOSED_STAGES

RECOMMENDATIONS = ("strong_no", "no", "yes", "strong_yes")
INTERVIEW_KINDS = ("phone", "video", "onsite", "technical")


def is_open(stage: str) -> bool:
    return stage in OPEN_STAGES


def rank(stage: str) -> int:
    return STAGES.index(stage)


def check_stage(stage: str) -> str:
    if stage not in STAGES:
        raise InvalidMove(f"{stage!r} is not a stage ({', '.join(STAGES)}).")
    return stage


def check_move(current: str, target: str) -> None:
    check_stage(target)
    if not is_open(current):
        raise InvalidMove(f"The application is {current}; it can't move any more.")
    if target not in OPEN_STAGES:
        raise InvalidMove(f"Use '{_command(target)}' to make an application {target}.")


def _command(stage: str) -> str:
    return {"hired": "offer accept", "rejected": "reject", "withdrawn": "withdraw"}[stage]
