"""Checking an answer against its question."""

from fieldbook.models import YESNO, Question


def clean_answer(question: Question, value):
    """The answer as stored, or None to clear it; a ValueError if it doesn't fit."""
    if value is None or value == "":
        return None
    if question.kind == "yesno":
        if value is True:
            return "yes"
        if value is False:
            return "no"
        text = str(value).strip().lower()
        if text not in YESNO:
            raise ValueError(f"{question.key} is answered yes, no or n/a, not {value!r}")
        return text
    if question.kind == "number":
        if isinstance(value, bool):
            raise ValueError(f"{question.key} needs a number")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{question.key} needs a number, not {value!r}") from None
        return int(number) if number.is_integer() else number
    if question.kind == "choice":
        text = str(value).strip()
        if text not in question.choices:
            raise ValueError(f"{question.key} is one of {', '.join(question.choices)}")
        return text
    return str(value)


def score(questions: list[Question], answers: dict) -> int | None:
    """The share of yes/no questions answered "yes", in percent, rounded half up.

    "n/a" and unanswered questions don't count; None when no yes/no question has a yes or
    no answer.
    """
    yes = no = 0
    for question in questions:
        if question.kind != "yesno":
            continue
        answer = answers.get(question.key)
        if answer == "yes":
            yes += 1
        elif answer == "no":
            no += 1
    total = yes + no
    if total == 0:
        return None
    return (200 * yes + total) // (2 * total)
