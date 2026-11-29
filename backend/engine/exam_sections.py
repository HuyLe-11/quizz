"""Restore document section order without changing stored identities."""

import re


IDENTITY = re.compile(
    r"(?P<prefix>.+)"
    r"_S(?P<section>\d+)"
    r"_Q(?P<number>\d+)"
    r"(?:_N\d+)?"
    r"(?:__page\d+_\d+)?$"
)

HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?"
    r"(?:\*\*|__)?\s*"
    r"((?:phần|phan|part|section|question)\s+"
    r"(?:[IVXLCDM]+|\d+))"
    r"(?=[. :)–—-]|$)",
    re.I,
)


def section_key(question):
    """Extract an existing verified parser identity."""

    match = IDENTITY.fullmatch(
        str(question.get("composite_id") or "")
    )

    if not match:
        return None

    number = int(match["number"])
    section = int(match["section"])

    if (
        section < 1
        or question.get("source_question_number") != number
    ):
        return None

    return (
        match["prefix"],
        section,
        number,
    )


def ordered_exam_questions(questions):
    """Restore section order for explicitly numbered exams."""

    keys = [
        section_key(question)
        for question in questions
    ]

    if not keys or any(key is None for key in keys):
        return list(questions)

    if (
        len({key[0] for key in keys}) != 1
        or len({key[1] for key in keys}) < 2
        or len(set(keys)) != len(keys)
    ):
        return list(questions)

    return [
        question
        for _, question in sorted(
            zip(keys, questions),
            key=lambda pair: pair[0],
        )
    ]


def section_metadata(question):
    """Expose section labels and original question numbering."""

    key = section_key(question)

    if key is None:
        return {}

    blocks = question.get("question_content") or []

    first = (
        blocks[0]
        if blocks and isinstance(blocks[0], dict)
        else {}
    )

    heading = HEADING.match(
        str(first.get("value") or "")
    )

    return {
        "section_index": key[1],
        "section_label": (
            heading[1]
            if heading
            else f"Phần {key[1]}"
        ),
        "pdf_question_number": key[2],
    }