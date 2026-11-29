"""Read-only classification of question response types."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict


def _fold(text: str) -> str:

    text = text.casefold().replace("đ", "d")

    text = unicodedata.normalize(
        "NFKD",
        text,
    )

    return " ".join(
        "".join(
            c
            for c in text
            if not unicodedata.combining(c)
        ).split()
    )


RULES = {
    "true_false": (
        r"\b(?:chon|danh dau|xac dinh)\s+"
        r"(?:la\s+)?dung\s*"
        r"(?:hoac|hay|/|,|va)\s*sai\b"
        r"|\b(?:mark|select|choose|indicate)\s+"
        r"(?:each\s+statement\s+as\s+)?"
        r"true\s*(?:or|/|and)\s*false\b"
    ),

    "single_choice": (
        r"\b(?:chon|khoanh)\s+(?:chi\s+)?"
        r"(?:mot|1|duy nhat mot)\s+"
        r"(?:phuong an|dap an|lua chon)\b"
        r"|\b(?:choose|select|pick)\s+"
        r"(?:only\s+)?(?:one|a single)\s+"
        r"(?:answer|option|response)\b"
    ),

    "multiple_choice": (
        r"\bchon\s+"
        r"(?:nhieu|tat ca cac|tat ca|mot hoac nhieu)\s+"
        r"(?:phuong an|dap an|lua chon)\b"
        r"|\b(?:choose|select|pick)\s+"
        r"(?:all\s+that\s+apply|"
        r"(?:all|multiple|one or more)\s+"
        r"(?:correct\s+)?(?:answers|options|responses))\b"
    ),

    "short_answer": (
        r"\b(?:tra loi ngan|short answer|"
        r"fill in the blanks?)\b"
        r"|\b(?:dien|ghi)\s+(?:ket qua|dap an)\b"
        r"[^.!?]*\bo tra loi\b"
        r"|\bket qua moi cau vao moi o tra loi\b"
    ),

    "matching": (
        r"\b(?:ghep noi|noi tuong ung|ghep cap)\b"
        r"|\bmatch\s+(?:each|the)\s+"
        r"[^.!?]*\b(?:with|to)\b"
    ),

    "essay": (
        r"\b(?:viet bai luan|viet bai van|"
        r"cau hoi tu luan)\b"
        r"|\bwrite\s+(?:an?|the)\s+essay\b"
    ),
}

RULES = {
    kind: re.compile(pattern)
    for kind, pattern in RULES.items()
}


@dataclass(frozen=True)
class TypeDecision:

    question_type: str
    confidence: str
    evidence: tuple[str, ...]
    issues: tuple[str, ...]
    requires_review: bool

    def as_dict(self) -> dict:
        return asdict(self)


def classify_question(question: dict) -> TypeDecision:
    """Classify a parsed question without modifying its contents."""

    # Shared passages must not be treated as instructions.
    instruction = question.get(
        "section_instruction"
    ) or ""

    heading = (
        _fold(instruction.splitlines()[0])
        if instruction.splitlines()
        else ""
    )

    explicit = [
        kind
        for kind, rule in RULES.items()
        if rule.search(heading)
    ]

    legacy = question.get("type")

    options = question.get(
        "mcp_options"
    ) or []

    pairs = question.get(
        "match_pairs"
    ) or []

    issues = []

    if len(explicit) > 1:

        return TypeDecision(
            "unknown",
            "low",
            tuple(
                "instruction:" + kind
                for kind in explicit
            ),
            ("conflicting_instructions",),
            True,
        )

    if explicit:

        kind = explicit[0]
        confidence = "high"
        evidence = (
            "instruction:" + kind,
        )

    elif legacy == "matching" and pairs:

        kind = "matching"
        confidence = "medium"

        evidence = (
            "legacy:matching",
            "structure:match_pairs",
        )

    elif legacy == "mcp" and len(options) >= 2:

        kind = (
            "multiple_choice"
            if question.get("multiple_choice") is True
            else "single_choice"
        )

        confidence = "medium"

        evidence = (
            "legacy:mcp",
            "structure:options",
            "legacy:selection_mode",
        )

    elif (
        legacy == "fill_in"
        and not options
        and not pairs
        and (
            not question.get("requires_source_image")
            or question.get(
                "source_format_review_only"
            ) is True
        )
    ):

        # A formatting warning does not invalidate an
        # otherwise inferred short-answer response.
        kind = "short_answer"
        confidence = "low"

        evidence = (
            "legacy:fill_in",
        )

        issues.append(
            "answer_format_unverified"
        )

    else:

        kind = "unknown"
        confidence = "low"

        evidence = (
            "structure:insufficient",
        )

        issues.append(
            "type_unresolved"
        )

    if kind in {
        "single_choice",
        "multiple_choice",
    }:

        if len(options) < 2:

            issues.append(
                "missing_choice_structure"
            )

        else:

            labels = [
                option.get("label")
                for option in options
            ]

            expected = list(
                "ABCDEFGH"[:len(labels)]
            )

            if labels != expected or any(
                not any(
                    isinstance(block.get("value"), str)
                    and block["value"].strip()
                    for block in option.get("content", [])
                )
                for option in options
            ):
                issues.append(
                    "incomplete_choice_structure"
                )

        if (
            kind == "single_choice"
            and question.get("multiple_choice") is True
        ):
            issues.append(
                "selection_mode_conflict"
            )

    elif kind == "true_false":

        issues.append(
            "statement_extraction_pending"
        )

    elif kind == "matching" and not pairs:

        issues.append(
            "missing_match_pairs"
        )

    elif (
        kind in {"short_answer", "essay"}
        and (options or pairs)
    ):

        issues.append(
            "response_structure_conflict"
        )

    return TypeDecision(
        question_type=kind,
        confidence=confidence,
        evidence=evidence,
        issues=tuple(issues),
        requires_review=(
            bool(issues)
            or confidence == "low"
        ),
    )