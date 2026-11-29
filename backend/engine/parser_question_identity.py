"""Plan document-local question identities without mutating parsed questions."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence


def plan_question_identities(
    questions: Sequence[dict],
    section_indices: Sequence[int],
    *,
    allow_zero_source_number: bool = False,
) -> list[dict]:

    if len(questions) != len(section_indices):
        raise ValueError(
            "One section index is required per question."
        )

    result = []
    occurrences = Counter()
    last_section = 0
    document_prefix = None
    seen = set()

    minimum_number = (
        0 if allow_zero_source_number else 1
    )

    for index, (q, section) in enumerate(
        zip(questions, section_indices),
        1,
    ):
        if (
            type(section) is not int
            or section < last_section
        ):
            raise ValueError(
                "Section indices must be nonnegative and ordered."
            )

        last_section = section

        number = q.get("question_id")

        if (
            type(number) is not int
            or number < minimum_number
        ):
            raise ValueError(
                "Invalid source question number."
            )

        legacy = q.get("composite_id")
        suffix = f"_Q{number:02d}"

        if (
            not isinstance(legacy, str)
            or not legacy.endswith(suffix)
        ):
            raise ValueError(
                "Unexpected legacy composite ID."
            )

        prefix = legacy[:-len(suffix)]

        if not prefix:
            raise ValueError(
                "Missing document prefix."
            )

        if document_prefix is None:
            document_prefix = prefix

        elif prefix != document_prefix:
            raise ValueError(
                "Mixed document prefixes."
            )

        key = (section, number)
        occurrences[key] += 1
        occurrence = occurrences[key]

        candidate = (
            f"{prefix}_S{section:02d}{suffix}"
            if section
            else legacy
        )

        if occurrence > 1:
            candidate += f"_N{occurrence:02d}"

        if candidate in seen:
            raise ValueError(
                "Composite ID collision in identity plan."
            )

        seen.add(candidate)

        result.append({
            "question_index": index,
            "section_index": section,
            "source_question_number": number,
            "source_number_occurrence": occurrence,
            "legacy_composite_id": legacy,
            "composite_id": candidate,
        })

    return result