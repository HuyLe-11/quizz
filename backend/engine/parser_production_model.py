"""Build live presentation metadata and persist it alongside legacy exam data."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from copy import deepcopy

from .parser_content_blocks import tokenize_content
from .parser_field_alignment import expected_fields, sha
from .parser_statement_recovery import build_recovery_report, read_native_lines
from .parser_table_content import build_table_content_report
from .parser_table_statements import build_table_statement_report
from .parser_text_statements import build_text_statement_report
from .parser_unified_model import build_unified_model
from .parser_display_fidelity import formula_review, optional_corrections
from .parser_unified_statements import build_unified_statement_report
from .pdf_passage_layout import restore_passage_layout


logger = logging.getLogger("quizpdf")

KEY = "question_presentation_v1"
DOCUMENT_KEY = "document_context_v1"

FIGURE_CUE = re.compile(
    r"\b(?:hình bên|hình dưới|hình sau|biểu đồ bên|"
    r"sơ đồ bên|figure below|figure shown|"
    r"diagram below|graph below)\b",
    re.I,
)

MEDIA = re.compile(
    r"<img\b|!\[[^\]]*\]\(",
    re.I,
)


def extract_document_context(pages):
    """Only explicit preamble bullets before the first section/question."""

    selected = []

    for line in (pages[0].splitlines() if pages else []):
        folded = "".join(
            c
            for c in unicodedata.normalize("NFD", line)
            if not unicodedata.combining(c)
        ).upper().strip("# *\t")

        if re.match(
            r"(?:(?:PHAN|PART|SECTION)\s+"
            r"(?:[IVXLCDM]+|\d+)[.:)]|"
            r"(?:CAU|QUESTION)\s*\d+)",
            folded,
        ):
            break

        if re.match(
            r"^[-+•]\s*(?:CHO BIET:|KHONG LAM TRON\b|"
            r"GIVEN:|DO NOT ROUND\b|"
            r"USE THE FOLLOWING CONSTANTS:)",
            folded,
        ):
            selected.append(line.strip())

    return "\n".join(selected)


def document_context(questions):
    return next(
        (
            q[DOCUMENT_KEY]
            for q in questions
            if q.get(DOCUMENT_KEY)
        ),
        "",
    )


def _fingerprint(q):
    # Child IDs, storage paths and confirmed answers
    # can change independently.
    data = [
        q["type"],
        bool(q["multiple_choice"]),
        q["question_content"],
        [
            [o["label"], o["content"]]
            for o in q["mcp_options"]
        ],
    ]

    return hashlib.sha256(
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _context(q):
    return [
        {
            "type": "text",
            "value": q[k],
        }
        for k in (
            "section_instruction",
            "shared_passage",
        )
        if q.get(k)
    ]


def attach_presentations(pdf, parsed):
    """Build presentation metadata and restore paragraph boundaries."""

    questions = parsed["questions"]
    pages = parsed["page_texts"]

    context_text = extract_document_context(pages)

    if questions and context_text:
        questions[0][DOCUMENT_KEY] = context_text

    types = parsed["diagnostics"]["question_type"]

    by_id = {
        d["composite_id"]: d["question_type"]
        for d in types["decisions"]
    }

    projections = {}

    try:
        text = build_text_statement_report(
            questions,
            pages,
            types,
        )

        table = build_table_statement_report(
            questions,
            pages,
            text,
        )

        native = (
            read_native_lines(pdf)
            if any(
                d["status"] == "partial"
                for d in text["decisions"]
            )
            else []
        )

        recovery = build_recovery_report(
            questions,
            pages,
            text,
            native,
        )

        unified = build_unified_statement_report(
            questions,
            types,
            text,
            table,
            recovery,
        )

        fields = [
            {
                "owner_id": owner,
                "scope": role,
                "source_length": len(value),
                "source_sha256": sha(value),
                "blocks": tokenize_content(value, owner),
            }
            for owner, (role, value, _, _) in
            expected_fields(questions, unified).items()
        ]

        tables = build_table_content_report(
            fields,
            unified,
            pages,
        )

        corrections = None

        try:
            corrections = optional_corrections(
                pdf,
                questions,
                unified,
                fields,
            )

        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            RuntimeError,
            AttributeError,
        ):
            logger.exception(
                "parser=correction_preview status=deferred"
            )

        model = build_unified_model(
            questions,
            types,
            unified,
            fields,
            tables,
            corrections,
            apply_previews=corrections is not None,
        )

        projections = {
            q["composite_id"]: q["presentation"]
            for q in model["questions"]
        }

    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        RuntimeError,
    ):
        logger.exception(
            "parser=presentation status=deferred"
        )

    # Restore each unique passage once.
    # Original parser fields remain unchanged.
    formatted_passages = restore_passage_layout(
        pdf,
        questions,
    )

    for q in questions:
        context = _context(q)

        passage = q.get("shared_passage")

        if passage in formatted_passages:
            context[-1]["value"] = (
                formatted_passages[passage]
            )

            # The API adds one newline between content
            # blocks. Add another to preserve the
            # boundary between passage and question.
            if q["question_content"]:
                context[-1]["value"] += "\n"

            if len(context) > 1:
                context[0]["value"] += "\n"

        stem = "\n".join(
            b["value"]
            for b in q["question_content"]
        )

        if (
            FIGURE_CUE.search(stem)
            and not MEDIA.search(stem)
        ):
            q["requires_source_image"] = True
            q["parse_fallback"] = True

            if not q.get("parser_warning"):
                q["parser_warning"] = (
                    "Cần đối chiếu hình minh họa "
                    "trong PDF gốc."
                )

        p = projections.get(q["composite_id"])

        values = [stem] + [
            b["value"]
            for o in q["mcp_options"]
            for b in o["content"]
        ]

        values += [
            b["value"]
            for st in (p or {}).get("statements", [])
            for b in st["content"]
        ]

        review = formula_review(values)

        if review:
            q["requires_source_image"] = True
            q["parse_fallback"] = True

            if not q.get("parser_warning"):
                q["parser_warning"] = (
                    "Cần đối chiếu công thức với PDF gốc."
                )

        q["question_content"] = (
            context + q["question_content"]
        )

        kind = by_id.get(q["composite_id"])

        # Do not overlay a corrected stem on media
        # or shared-context projections.
        corrected = bool(
            p
            and p["applied_preview_owners"]
            and not q.get("shared_passage")
            and not any(
                MEDIA.search(value)
                for value in values
            )
            and not FIGURE_CUE.search(stem)
            and not review
        )

        # Preserve existing matching and IELTS TF/NG modes.
        if (
            q["type"] in {"matching", "true_false_ng"}
            and kind != "true_false"
        ):
            continue

        mode = (
            p["response_mode"]
            if p
            else "review"
        )

        # Choice and short-answer content remains
        # authoritative in the legacy model.
        if (
            mode not in {"true_false", "review"}
            and kind != "true_false"
        ):
            if (
                not q.get("requires_source_image")
                and not corrected
            ):
                continue

            mode = "legacy"

        if not p and kind not in {
            "true_false",
            "single_choice",
            "multiple_choice",
            "short_answer",
        }:
            continue

        entry = {
            "semantic_type": kind,
            "response_mode": mode,
            "requires_review": bool(
                not p
                or p["requires_review"]
                or q.get("requires_source_image")
            ),
            "requires_source_image": bool(
                q.get("requires_source_image")
            ),
            "issues": (
                list(p["issues"]) + review
                if p
                else ["projection_unavailable"] + review
            ),
            "fingerprint": _fingerprint(q),
        }

        if mode == "true_false":
            entry["question_content"] = (
                context
                + deepcopy(p["question_content"])
            )

            entry["statements"] = [
                {
                    "label": s["label"],
                    "content": deepcopy(s["content"]),
                    "correct_answer": s["correct_answer"],
                }
                for s in p["statements"]
            ]

        if mode == "legacy" and corrected:
            entry["corrected_question_content"] = (
                context
                + deepcopy(p["question_content"])
            )

            entry["correction_previews"] = deepcopy(
                p["correction_previews"]
            )

        q[KEY] = entry

    return questions


def presentation_index(questions):
    """Called after question IDs and scan recovery."""

    result = {}

    for q in questions:
        p = q.get(KEY)

        if not p:
            continue

        entry = deepcopy(p)

        if entry["fingerprint"] != _fingerprint(q):
            entry = {
                "semantic_type": p["semantic_type"],
                "response_mode": (
                    "legacy"
                    if p["response_mode"] == "legacy"
                    else "review"
                ),
                "requires_source_image": bool(
                    q.get("requires_source_image")
                    or p.get("requires_source_image")
                ),
                "requires_review": True,
                "issues": ["legacy_content_changed"],
                "fingerprint": _fingerprint(q),
            }

        if q["id"] in result:
            raise ValueError(
                "Duplicate presentation record ID"
            )

        result[q["id"]] = entry

    return result


def apply_presentation(item, question, exam):
    """Project a persisted sidecar; preserve older API contracts."""

    index = (
        exam.get("extra") or {}
    ).get(KEY, {})

    p = (
        index.get(question.get("id"))
        if isinstance(index, dict)
        else None
    )

    if not isinstance(p, dict):
        return item

    mode = p.get("response_mode")

    if mode not in {
        "true_false",
        "review",
        "legacy",
    }:
        return item

    valid = (
        p.get("fingerprint")
        == _fingerprint(question)
    )

    if not valid and mode != "legacy":
        mode = "review"

    item.update(
        semantic_type=p.get("semantic_type"),
        requires_source_image=bool(
            p.get("requires_source_image")
        ),
        requires_review=(
            not valid
            or bool(p.get("requires_review"))
        ),
    )

    item["formula_review"] = [
        value
        for value in p.get("issues", [])
        if value in {
            "ambiguous_angle_pi_notation",
            "invalid_formula_syntax",
            "unresolved_formula_delimiter",
        }
    ]

    if mode == "legacy":
        if valid and p.get(
            "corrected_question_content"
        ):
            item["question"] = "\n".join(
                b["value"]
                for b in p[
                    "corrected_question_content"
                ]
            )

        return item

    item["response_mode"] = mode

    if mode == "true_false":
        def text(blocks):
            return "\n".join(
                b["value"]
                for b in blocks
            )

        item["question"] = text(
            p["question_content"]
        )

        item["statements"] = [
            {
                "label": s["label"],
                "content": text(s["content"]),
                "correct_answer": s["correct_answer"],
            }
            for s in p["statements"]
        ]

        item["options"] = []
        item["option_answer"] = []
        item["user_confirmed_answer"] = None

    return item