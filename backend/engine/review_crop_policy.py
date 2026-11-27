"""Conservative policy for deferring optional source review crops."""

import logging
import re
from typing import Callable

logger = logging.getLogger("quizpdf")

IMAGE_REFERENCE = re.compile(
    r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["'][^>]*>"""
    r"""|!\[[^\]]*\]\(([^)]+)\)""",
    re.IGNORECASE,
)

IMAGE_MARKER = re.compile(r"<img\b|!\[", re.IGNORECASE)

FORMAT_DEPENDENT = re.compile(
    r"\bunderlined\b|\bgạch\s+chân\b|"
    r"\bbolded\b|\bin\s+đậm\b|"
    r"\bitalicized\b|\bin\s+nghiêng\b|"
    r"<u\b|<ins\b",
    re.IGNORECASE,
)

REVIEW_FIELDS = (
    "parse_fallback",
    "parser_warning",
    "requires_review",
    "formula_review",
    "issues",
    "review_issues",
    "requires_statement_review",
)


def _block_text(blocks) -> str:
    if not isinstance(blocks, list):
        return ""

    return "\n".join(
        block["value"]
        for block in blocks
        if isinstance(block, dict)
        and isinstance(block.get("value"), str)
    )


def _raw_content(question: dict) -> str:
    values = [
        _block_text(question.get("question_content")),
    ]

    for option in question.get("mcp_options") or []:
        if isinstance(option, dict):
            values.append(_block_text(option.get("content")))

    return "\n".join(values)


def _projected_content(item: dict) -> str:
    values = [str(item.get("question") or "")]

    for option in item.get("options") or []:
        if isinstance(option, dict):
            values.append(str(option.get("content") or ""))

    return "\n".join(values)


def _media_references(text: str) -> set[str] | None:
    matches = list(IMAGE_REFERENCE.finditer(text))

    if len(matches) != len(IMAGE_MARKER.findall(text)):
        return None

    references = set()

    for match in matches:
        path = (match.group(1) or match.group(2) or "").strip()

        if not path:
            return None

        references.add(path)

    return references


def _complete_choices(item: dict) -> bool:
    if item.get("type") != "mcp":
        return False

    if item.get("response_mode") not in {
        None,
        "legacy",
        "single_choice",
        "multiple_choice",
        "image_choice",
    }:
        return False

    if not isinstance(item.get("question"), str):
        return False

    if not item["question"].strip():
        return False

    options = item.get("options")

    if not isinstance(options, list):
        return False

    if not 2 <= len(options) <= 8:
        return False

    if not all(isinstance(option, dict) for option in options):
        return False

    labels = [option.get("label") for option in options]

    if labels != list("ABCDEFGH"[:len(options)]):
        return False

    return all(
        isinstance(option.get("content"), str)
        and bool(option["content"].strip())
        for option in options
    )


def can_defer_review_crop(
    question: dict,
    projected: dict,
    inline: dict,
    crop_images: dict[str, bytes],
    *,
    auto_media_only: bool = False,
) -> bool:
    """Defer only when the existing structured view is sufficient."""

    if not _complete_choices(projected):
        return False

    if question.get("shared_passage") or projected.get("shared_passage"):
        return False

    if any(
        question.get(field) or projected.get(field)
        for field in REVIEW_FIELDS
    ):
        return False

    if (
        question.get("requires_source_image")
        or projected.get("requires_source_image")
    ) and not auto_media_only:
        return False

    raw = _raw_content(question)
    rendered = _projected_content(projected)

    if FORMAT_DEPENDENT.search(raw + "\n" + rendered):
        return False

    raw_refs = _media_references(raw)
    rendered_refs = _media_references(rendered)

    if raw_refs is None or rendered_refs is None:
        return False

    references = raw_refs | rendered_refs

    if auto_media_only and not references:
        return False

    for reference in references:
        path = inline.get(reference)

        if not isinstance(path, str):
            return False

        contents = crop_images.get(path)

        if not isinstance(contents, bytes) or not contents:
            return False

    return True


def defer_review_crops(
    exam: dict,
    questions: list[dict],
    crop_images: dict[str, bytes],
    project_question: Callable,
    *,
    auto_media_ids: set[str] | None = None,
    media_key: str = "inline_media_v1",
) -> dict[str, int]:
    """Remove only optional full-question crops from a fresh bundle."""

    auto_media_ids = auto_media_ids or set()

    before_count = len(crop_images)
    before_bytes = sum(map(len, crop_images.values()))

    candidates = []

    for question in questions:
        asset = question.get("asset")

        if not isinstance(asset, dict):
            continue

        question_id = question.get("id")

        expected_path = (
            f"{exam['id']}/question-{question_id}.png"
        )

        if (
            not question_id
            or asset.get("crop_status") != "success"
            or asset.get("image_path") != expected_path
            or expected_path not in crop_images
        ):
            continue

        try:
            projected, inline = project_question(question, exam)

            allowed = can_defer_review_crop(
                question,
                projected,
                inline,
                crop_images,
                auto_media_only=question_id in auto_media_ids,
            )

        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            RuntimeError,
            AttributeError,
        ):
            logger.exception(
                "cloud=review_crop_policy status=kept question=%s",
                question_id,
            )
            continue

        if allowed:
            candidates.append((question, expected_path))

    # Preserve all inline media and paths still used by other questions.
    protected_paths = set()

    media = (exam.get("extra") or {}).get(media_key, {})

    for entry in media.values():
        for asset in entry.get("assets", {}).values():
            if isinstance(asset, dict) and asset.get("image_path"):
                protected_paths.add(asset["image_path"])

    candidate_ids = {
        question["id"]
        for question, _ in candidates
    }

    for question in questions:
        if question.get("id") in candidate_ids:
            continue

        asset = question.get("asset") or {}

        if asset.get("image_path"):
            protected_paths.add(asset["image_path"])

    deferred = 0

    for question, path in candidates:
        if path in protected_paths:
            continue

        question["asset"] = {
            "image_path": None,
            "page_number": question.get("page_number"),
            "crop_coordinates": None,
            "crop_status": "not_created",
            "source": None,
        }

        crop_images.pop(path, None)
        deferred += 1

        logger.info(
            "cloud=review_crop status=deferred question=%s",
            question["id"],
        )

    after_bytes = sum(map(len, crop_images.values()))

    result = {
        "deferred": deferred,
        "images_before": before_count,
        "images_after": len(crop_images),
        "bytes_before": before_bytes,
        "bytes_after": after_bytes,
        "bytes_saved": before_bytes - after_bytes,
    }

    logger.info(
        "cloud=review_crop_policy status=completed "
        "deferred=%d images_before=%d images_after=%d "
        "bytes_saved=%d",
        deferred,
        before_count,
        len(crop_images),
        result["bytes_saved"],
    )

    return result
