"""Build a bounded sample from the selected exam and its recent attempts."""

import json
import re
from collections import deque
from typing import Any


ATTEMPT_LIMIT = 5
QUESTION_LIMIT = 30
CONTEXT_BYTES = 16_000

_IDENTIFIERS = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|"
    r"\beyJ[\w-]+\.[\w-]+\.[\w-]+\b|"
    r"\b(?:Bearer\s+\S+|(?:sb_secret_|sb_publishable_|sk-)[\w-]+)",
    re.IGNORECASE,
)


def _text(blocks: Any) -> str:
    if (
        not isinstance(blocks, list)
        or not blocks
        or any(
            not isinstance(block, dict)
            or block.get("type") not in (
                "text",
                "latex",
                "code",
            )
            or not isinstance(
                block.get("value"),
                str,
            )
            for block in blocks
        )
    ):
        return ""

    value = "\n".join(
        block["value"]
        for block in blocks
    )

    return (
        value.strip()
        if not re.search(
            r"!\[|<img\b",
            value,
            re.IGNORECASE,
        )
        else ""
    )


def _rows(value: Any) -> list[dict] | None:
    if (
        isinstance(value, list)
        and all(
            isinstance(row, dict)
            for row in value
        )
    ):
        return value

    return None


def _question(row: dict) -> dict | None:
    stem = _text(
        row.get("question_content")
    )

    if not stem:
        return None

    kind = row.get("type")

    item = {
        "question": stem,
        "type": kind,
    }

    if kind in ("mcp", "true_false_ng"):
        options = _rows(
            row.get("mcp_options")
        )

        if not options or any(
            not isinstance(o.get("label"), str)
            or not o["label"]
            or type(o.get("is_correct")) is not bool
            for o in options
        ):
            return None

        correct = [
            o["label"]
            for o in options
            if o["is_correct"]
        ]

        if kind == "mcp":
            detection = row.get(
                "red_mark_detection"
            )

            if (
                isinstance(detection, dict)
                and detection.get(
                    "user_confirmed_answer"
                )
            ):
                correct = [
                    detection["user_confirmed_answer"]
                ]

            choices = {
                o["label"]: _text(
                    o.get("content")
                )
                for o in options
            }

            if (
                len(choices) != len(options)
                or len(choices) < 2
                or not all(choices.values())
                or not correct
                or any(
                    not isinstance(label, str)
                    or label not in choices
                    for label in correct
                )
                or (
                    not row.get("multiple_choice")
                    and len(correct) != 1
                )
            ):
                return None

        else:
            choices = [
                "true",
                "false",
                "ng",
            ]

            if (
                len(correct) != 1
                or correct[0] not in choices
            ):
                return None

        item.update(
            options=choices,
            correct_answer=correct,
        )

    elif kind == "fill_in":
        rows = _rows(
            row.get("fill_in_answers")
        )

        correct = [
            _text(
                answer.get("content")
            )
            for answer in rows or []
        ]

        if not correct or not all(correct):
            return None

        item["correct_answer"] = correct

    elif kind == "matching":
        pairs = _rows(
            row.get("match_pairs")
        )

        descriptions = []
        choices = []
        correct = {}

        for pair in pairs or []:
            answer = _text(
                pair.get("answer_content")
            )

            if not answer:
                return None

            choices.append(answer)

            description = _text(
                pair.get("description_content")
            )

            if (
                description
                and not pair.get("is_distractor")
            ):
                correct[
                    str(len(descriptions))
                ] = answer

                descriptions.append(
                    description
                )

            elif (
                pair.get("description_content")
                and not pair.get("is_distractor")
            ):
                return None

        if not correct:
            return None

        item.update(
            descriptions=descriptions,
            options=choices,
            correct_answer=correct,
        )

    else:
        return None

    return item


def _observation(
    question: dict,
    answer: dict,
    result: dict,
) -> dict | None:

    # Older attempts may not contain is_graded.
    # Preserve compatibility with those attempts.
    # Explicitly ungraded or malformed grading states
    # must not become evidence of learning weaknesses.
    if (
        "is_graded" in result
        and result["is_graded"] is not True
    ):
        return None

    # Grouped true/false statements use a different
    # response contract from ordinary multiple choice.
    # Do not reinterpret them as unanswered questions.
    if "statement_values" in answer:
        return None

    kind = question["type"]

    correct = question[
        "correct_answer"
    ]

    field, empty = {
        "mcp": (
            "selected_options",
            [],
        ),

        "true_false_ng": (
            "true_false_value",
            "",
        ),

        "fill_in": (
            "fill_in_values",
            [],
        ),

        "matching": (
            "matching_selections",
            {},
        ),
    }[kind]

    selected = answer.get(
        field,
        empty,
    )

    if (
        type(selected) is not type(empty)
        or any(
            key in answer
            for key in (
                "selected_options",
                "true_false_value",
                "fill_in_values",
                "matching_selections",
            )
            if key != field
        )
    ):
        return None

    if kind == "matching":
        if any(
            key not in correct
            or not isinstance(value, str)
            or (
                value
                and value not in question["options"]
            )
            for key, value in selected.items()
        ):
            return None

        selected = {
            key: value
            for key, value in selected.items()
            if value
        }

        matches = selected == correct

    elif kind == "true_false_ng":
        if (
            selected
            and selected not in question["options"]
        ):
            return None

        matches = selected == correct[0]

    elif kind == "mcp":
        if any(
            not isinstance(value, str)
            or value not in question["options"]
            for value in selected
        ):
            return None

        matches = (
            set(selected) == set(correct)
        )

    else:
        if (
            len(selected) > 1
            or any(
                not isinstance(value, str)
                for value in selected
            )
        ):
            return None

        selected = (
            selected[0].strip()
            if selected
            else ""
        )

        matches = (
            bool(selected)
            and selected.lower()
            in {
                value.lower()
                for value in correct
            }
        )

    # Skip observations that cannot be reconciled
    # with the currently stored answer key.
    if (
        type(result.get("is_correct")) is not bool
        or matches != result["is_correct"]
    ):
        return None

    return {
        "selected_answer": selected,

        "outcome": (
            "correct"
            if matches
            else "incorrect"
        ) if selected else "blank",
    }


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return _IDENTIFIERS.sub(
            "[redacted]",
            value,
        )

    if isinstance(value, list):
        return [
            _redact(item)
            for item in value
        ]

    if isinstance(value, dict):
        return {
            _redact(key): _redact(item)
            for key, item in value.items()
        }

    return value


def build_learning_context(
    exam: dict,
    attempts: list[dict],
    *,
    exam_id: str,
    owner_id: str,
) -> list[dict]:
    """Join integer question IDs and retain whole questions
    with recent, valid grading observations.
    """

    if (
        exam.get("id") != exam_id
        or exam.get("owner_id") != owner_id
    ):
        return []

    questions = {
        row["question_id"]: parsed

        for row in _rows(
            exam.get("questions")
        ) or []

        if row.get("exam_id") == exam_id

        and type(
            row.get("question_id")
        ) is int

        and (
            parsed := _question(row)
        ) is not None
    }

    history: dict[
        int,
        list[dict],
    ] = {}

    for attempt in attempts[:ATTEMPT_LIMIT]:
        if (
            not isinstance(attempt, dict)
            or attempt.get("exam_id") != exam_id
            or attempt.get("owner_id") != owner_id
        ):
            continue

        answers = attempt.get(
            "answers"
        )

        if not isinstance(answers, dict):
            continue

        seen = set()

        for result in _rows(
            attempt.get("question_results")
        ) or []:

            number = result.get(
                "question_id"
            )

            if (
                type(number) is not int
                or number not in questions
                or number in seen
            ):
                continue

            seen.add(number)

            question = questions[
                number
            ]

            answer = answers.get(
                str(number),
                {},
            )

            if (
                not isinstance(answer, dict)

                or result.get("type")
                != question["type"]

                or (
                    str(number) in answers

                    and (
                        type(
                            answer.get("question_id")
                        ) is not int

                        or answer["question_id"]
                        != number
                    )
                )
            ):
                continue

            observation = _observation(
                question,
                answer,
                result,
            )

            if observation is not None:
                completed_at = attempt.get(
                    "completed_at"
                )

                if (
                    type(completed_at) is int
                    and completed_at >= 0
                ):
                    observation[
                        "completed_at_ms"
                    ] = completed_at

                history.setdefault(
                    number,
                    [],
                ).append(observation)

    # Repository order is newest first.
    # Retain both strengths and weaknesses.
    buckets: dict[
        str,
        list[int],
    ] = {
        "incorrect": [],
        "correct": [],
        "blank": [],
    }

    for number, observations in history.items():
        buckets[
            observations[0]["outcome"]
        ].append(number)

    queues = {
        key: deque(numbers)
        for key, numbers in buckets.items()
    }

    sample: list[dict] = []

    # Reserve bytes for JSON list brackets.
    remaining = CONTEXT_BYTES - 2

    while (
        any(queues.values())
        and len(sample) < QUESTION_LIMIT
    ):
        for outcome in (
            "incorrect",
            "correct",
            "incorrect",
            "incorrect",
            "blank",
        ):
            if (
                not queues[outcome]
                or len(sample) == QUESTION_LIMIT
            ):
                continue

            number = queues[
                outcome
            ].popleft()

            item = _redact({
                **questions[number],

                "observations":
                    history[number],
            })

            size = (
                len(
                    json.dumps(
                        item,
                        ensure_ascii=False,
                    ).encode("utf-8")
                )
                + 2
            )

            if size <= remaining:
                sample.append(item)
                remaining -= size

    return sample