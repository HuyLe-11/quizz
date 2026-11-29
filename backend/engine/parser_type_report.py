"""Build a JSON-ready semantic type report."""

from __future__ import annotations

from collections import Counter

from .parser_question_type import (
    TypeDecision,
    classify_question,
)


def build_question_type_report(
    questions: list[dict],
) -> dict:
    rows = []

    types = Counter()
    confidence = Counter()
    issues = Counter()

    review_count = 0

    for index, question in enumerate(questions, 1):
        if question.get("blocking_structure_review"):
            decision = TypeDecision(
                "unknown",
                "low",
                ("structure:merged_choice",),
                ("peer_choice_count",),
                True,
            )
        else:
            decision = classify_question(question)

        types[decision.question_type] += 1
        confidence[decision.confidence] += 1
        issues.update(decision.issues)

        review_count += int(
            decision.requires_review
        )

        rows.append(
            {
                "question_index": question.get(
                    "question_index",
                    index,
                ),
                "section_index": question.get(
                    "section_index",
                    0,
                ),
                "source_question_number": question.get(
                    "source_question_number",
                    question.get("question_id"),
                ),
                "composite_id": question.get(
                    "composite_id"
                ),
                "legacy_type": question.get("type"),
                "question_type": decision.question_type,
                "confidence": decision.confidence,
                "evidence": list(decision.evidence),
                "issues": list(decision.issues),
                "requires_review": decision.requires_review,
            }
        )

    return {
        "schema_version": 1,
        "total_questions": len(rows),
        "question_types": dict(types),
        "confidence": dict(confidence),
        "issues": dict(issues),
        "requires_review": review_count,
        "decisions": rows,
    }