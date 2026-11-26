"""Database-independent, conservative exam-question parser.

Recognizes page-ordered OCR Markdown. Keeps section instructions, passages,
question boundaries and choice text distinct; never infers correct answers.
Recognized answer-key material is excluded from question content.
"""
from __future__ import annotations

import re
import unicodedata

from .ocr_option_recovery import recover_four_options, outside_inline_matches


CODE_FENCE = chr(96) * 3

QUESTION_START = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*"
    r"(?:Câu(?:\s+hỏi|\s+số)?|Cau(?:\s+hoi|\s+so)?|Question|Q)\s*"
    r"(\d{1,4})\s*[.:)\-]?\s*(?:\*\*|__)?\s*(.*)$",
    re.I,
)

NUMBERED_START = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?(\d{1,3})[.)]\s*"
    r"(?:\*\*|__)?\s+(.+)$"
)

SPLIT_QUESTION_PREFIX = re.compile(
    r"(?:Câu(?:\s+hỏi|\s+số)?|Cau(?:\s+hoi|\s+so)?|Question|Q)",
    re.I,
)

SPLIT_QUESTION_NUMBER = re.compile(
    r"\d{1,4}(?:[.:)\-](?:\s+.+)?|\s+.+)?"
)

OPTION_START = re.compile(
    r"^\s*(?:[-*+•○◯◉●]\s*)?(?:\*\*|__)?\s*"
    r"(?:\(([A-H])\)|([A-H])[.):])\s*(?:\*\*|__)?\s*(.*)$",
    re.I,
)

TABLE_OPTION = re.compile(
    r"^\s*\|\s*(?:\*\*|__)?\s*([A-H])[.):]?\s*"
    r"(?:\*\*|__)?\s*\|\s*(.*?)\s*\|\s*$",
    re.I,
)

INLINE_OPTION = re.compile(
    r"(?<![\w])(?:\*\*|__)?([A-H])[.):]\s*(?:\*\*|__)?\s+",
    re.I,
)

LAYOUT_MARKER = re.compile(
    r"(?<!\S)(?:\*\*|__)?"
    r"(?:[（(]([A-HＡ-Ｈ])[）)]|([A-HＡ-Ｈ])[.):,．）：，])"
    r"(?:\*\*|__)?[ \t]*"
)

SECTION_START = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*(?:"
    r"Mark\s+the\s+letter\b|"
    r"Read\s+the\s+(?:following\s+)?(?:passage|text)\b|"
    r"(?:Question\s+[IVXLCDM]+\s*[.:-]\s*)?Choose\s+the\s+letter\b|"
    r"Choose\s+the\s+(?:best|correct)\b|"
    r"Select\s+the\s+(?:best|correct)\b|"
    r"Identify\s+the\b|"
    r"Chọn\s+(?:đáp\s+án|câu|phương\s+án)\b|"
    r"Đọc\s+(?:đoạn|bài)\b)",
    re.I,
)

EXAM_END = re.compile(
    r"^\s*[-–—\s]*HẾT\s*[-–—\s]*$",
    re.I,
)

PAGE_NOISE = re.compile(
    r"^\s*(?:(?:Trang|Page)\s+\d+(?:\s*[/|]\s*\d+)?|"
    r"\d+\s*/\s*\d+)\s*$",
    re.I,
)

LMS_NOISE = re.compile(
    r"^(?:Select\s+one\s*:|Select\s+all\s+that\s+apply\s*:|Complete|"
    r"Not\s+yet\s+answered|Flag\s+question|"
    r"Mark\s+\d+(?:[.,]\d+)?\s+out\s+of\s+\d+(?:[.,]\d+)?|"
    r"Question\s+text|Remove\s+flag)$",
    re.I,
)

FILL_IN_HINT = re.compile(
    r"(?:điền\s+(?:vào|từ)|trả\s+lời\s+ngắn|"
    r"fill\s+in|short\s+answer|_{3,})",
    re.I,
)

REFERENCE_MARKER_LINE = re.compile(
    r"^[A-D](?:\s+[A-D]){0,3}$",
    re.I,
)

EMBEDDED_DIRECTIVE = re.compile(
    r"\s+(?=(?:\*\*|__)?(?:Mark\s+the\s+letter|"
    r"Read\s+the\s+(?:following\s+)?passage)\b)",
    re.I,
)

OCR_PUNCTUATION = str.maketrans(
    "ＡＢＣＤＥＦＧＨａｂｃｄｅｆｇｈ．：）",
    "ABCDEFGHabcdefgh.:)",
)

ANSWER_KEY_HEADING = re.compile(
    r"(?:DAP\s+AN(?:\s+(?:THAM\s+KHAO|CHINH\s+THUC))?|"
    r"BANG\s+DAP\s+AN|HUONG\s+DAN\s+CHAM|"
    r"ANSWER\s+KEYS?|KEY\s+TO\s+(?:THE\s+)?ANSWERS?)"
    r"(?:\s+(?:MA\s+DE|DE\s+SO|EXAM\s+CODE)\s*[:#]?\s*"
    r"(?:\[[A-Z0-9-]{1,20}\]|\([A-Z0-9-]{1,20}\)|"
    r"[A-Z0-9-]{1,20}))?",
    re.I,
)

ANSWER_KEY_INSTITUTION = re.compile(
    r"^(?:BO|SO|PHONG)\s+(?:(?:GIAO\s+DUC)|"
    r"(?:GD\s*(?:VA|&)\s*DT))\b",
    re.I,
)


def _slug(value: str) -> str:
    ascii_value = (
        unicodedata.normalize("NFKD", value)
        .encode("ascii", "ignore")
        .decode()
        .lower()
    )
    return re.sub(
        r"[^a-z0-9]+", "_", ascii_value
    ).strip("_") or "pdf_quiz"


def _block(text: str) -> list[dict[str, str]]:
    text = text.strip()

    if not text:
        return []

    if any(
        marker in text
        for marker in ("$", "\\(", "\\[", "\\underline")
    ):
        return [{"type": "latex", "value": text}]

    return [{"type": "text", "value": text}]


def _clean_line(line: str) -> str:
    return (
        line.replace("\ufeff", "")
        .replace("\u200b", "")
        .replace("\u00a0", " ")
        .translate(OCR_PUNCTUATION)
        .strip()
    )


def _normalize_heading(line: str) -> str:
    text = line.replace("Đ", "D").replace("đ", "d")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(
        char for char in text
        if not unicodedata.combining(char)
    )
    text = re.sub(r"<[^>]*>", " ", text)
    text = re.sub(
        r"^[\s#*_`~:;\-–—]+|[\s#*_`~:;\-–—]+$",
        "",
        text,
    )

    return " ".join(text.upper().split())


def _is_answer_key_heading(line: str) -> bool:
    return bool(
        ANSWER_KEY_HEADING.fullmatch(
            _normalize_heading(line)
        )
    )


def _join_split_question_headings(
    page_texts: list[str],
) -> list[str]:
    """Join observed question prefixes and numbers on adjacent lines."""

    pages = []
    in_code = False

    for page in page_texts:
        lines = (page or "").splitlines(keepends=True)
        output = []
        i = 0

        while i < len(lines):
            raw = lines[i]
            line = _clean_line(raw)

            if line.startswith(CODE_FENCE):
                in_code = not in_code

            elif (
                not in_code
                and i + 1 < len(lines)
                and SPLIT_QUESTION_PREFIX.fullmatch(line)
                and SPLIT_QUESTION_NUMBER.fullmatch(
                    _clean_line(lines[i + 1])
                )
            ):
                output.append(
                    raw.rstrip() + " " + lines[i + 1].lstrip()
                )

                i += 2
                continue

            output.append(raw)
            i += 1

        pages.append("".join(output))

    return pages


def _strip_answer_key_pages(
    page_texts: list[str],
) -> list[str]:
    """Remove answer-key material while retaining preceding questions."""

    kept: list[str] = []
    in_code = False
    seen_question = False

    for page in _join_split_question_headings(page_texts):
        lines = (page or "").splitlines()

        heading = None
        page_question = False
        page_option = False

        for index, raw in enumerate(lines):
            line = _clean_line(raw)

            if line.startswith(CODE_FENCE):
                in_code = not in_code
                continue

            if in_code:
                continue

            if _is_answer_key_heading(line):
                heading = index
                break

            if (
                QUESTION_START.match(line)
                or NUMBERED_START.match(line)
            ):
                page_question = True

            if _match_option(line):
                page_option = True

        if heading is None:
            kept.append(page or "")
            seen_question = seen_question or page_question
            continue

        if not (
            page_question
            or (seen_question and page_option)
        ):
            break

        cut_at = heading
        probe = heading - 1

        while probe >= 0 and not lines[probe].strip():
            probe -= 1

        if (
            probe >= 0
            and ANSWER_KEY_INSTITUTION.match(
                _normalize_heading(lines[probe])
            )
        ):
            cut_at = probe

        kept.append("\n".join(lines[:cut_at]))
        break

    return kept


def _split_embedded_directive(
    raw_line: str,
) -> list[str]:
    match = EMBEDDED_DIRECTIVE.search(raw_line)

    if match and re.search(
        r"\bD[.):]\s+",
        raw_line[:match.start()],
        re.I,
    ):
        return [
            raw_line[:match.start()],
            raw_line[match.end():],
        ]

    return [raw_line]


def _is_noise(line: str) -> bool:
    return bool(
        PAGE_NOISE.match(line)
        or LMS_NOISE.match(line)
        or re.fullmatch(r"\|[\s|:-]+\|", line)
        or "TAILIEUDIEUKY ©" in line.upper()
        or re.match(
            r"^Trang\s+\d+\s*/\s*\d+\s*-\s*Mã\s+đề",
            line,
            re.I,
        )
    )


def _content_table_separator(
    lines: list[str],
    index: int,
) -> bool:
    """Preserve separators belonging to actual Markdown tables."""

    if index == 0 or index + 1 >= len(lines):
        return False

    before, line, after = (
        _clean_line(lines[i])
        for i in (index - 1, index, index + 1)
    )

    if not all(
        value.startswith("|") and value.endswith("|")
        for value in (before, line, after)
    ):
        return False

    cells = [
        part.strip()
        for part in line[1:-1].split("|")
    ]

    return (
        bool(cells)
        and all(
            re.fullmatch(r":?-{3,}:?", part)
            for part in cells
        )
        and before.count("|") == line.count("|") == after.count("|")
        and not TABLE_OPTION.match(before)
        and not re.fullmatch(r"\|[\s|:-]+\|", before)
        and not re.fullmatch(r"\|[\s|:-]+\|", after)
    )


def _inline_options(
    line: str,
    expected_first: str = "A",
) -> tuple[str, list[dict[str, str]]]:
    matches = outside_inline_matches(INLINE_OPTION, line)

    if expected_first == "A" and len(matches) < 4:
        recovered = recover_four_options(line)

        if recovered is not None:
            return recovered

    if len(matches) < 2:
        return line, []

    labels = [
        match.group(1).upper()
        for match in matches
    ]

    if labels[0] != expected_first or any(
        ord(right) != ord(left) + 1
        for left, right in zip(labels, labels[1:])
    ):
        return line, []

    choices = []

    for index, match in enumerate(matches):
        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(line)
        )

        choices.append({
            "label": labels[index],
            "text": line[match.end():end].strip(),
        })

    return line[:matches[0].start()].strip(), choices


def _match_option(line: str) -> tuple[str, str] | None:
    table = TABLE_OPTION.match(line)

    if table:
        return (
            table.group(1).upper(),
            table.group(2).strip(),
        )

    option = OPTION_START.match(line)

    if option:
        return (
            (option.group(1) or option.group(2)).upper(),
            option.group(3).strip(),
        )

    return None


def following_anchored_options(
    lines: list[str],
    index: int,
) -> bool:
    """Bounded, same-page evidence of a separate A/B option run."""

    expected = "A"

    for raw in lines[index + 1:index + 13]:
        line = _clean_line(raw)

        if not line or _is_noise(line):
            continue

        if (
            QUESTION_START.match(line)
            or NUMBERED_START.match(line)
            or SECTION_START.match(line)
            or EXAM_END.fullmatch(line)
            or _is_answer_key_heading(line)
            or line.startswith(CODE_FENCE)
            or re.match(
                r"^(?:PHAN|PART|SECTION)\s+"
                r"(?:[IVXLCDM]+|\d+)(?:[. :)–—-]|$)",
                _normalize_heading(line),
            )
        ):
            return False

        matches = outside_inline_matches(
            LAYOUT_MARKER,
            line,
        )

        if not matches or line[:matches[0].start()].strip():
            if expected != "A":
                return False
            continue

        for i, match in enumerate(matches):
            label = unicodedata.normalize(
                "NFKC",
                match.group(1) or match.group(2),
            )

            end = (
                matches[i + 1].start()
                if i + 1 < len(matches)
                else len(line)
            )

            if (
                label != expected
                or not line[match.end():end].strip()
            ):
                return False

            if label == "B":
                return True

            expected = "B"

    return False


def _numbered_boundary(
    current: dict,
    header: re.Match,
    lines: list[str],
    index: int,
    page_number: int,
    previous_blank: bool,
) -> tuple[bool, bool]:
    """Return (accept, review) for an observed numbered boundary."""

    number = int(header.group(1))
    previous = current["number"]

    sequential = number == previous + 1
    new_page = page_number != current["page_number"]
    separated = previous_blank or new_page

    choices = current["options"]

    complete = (
        len(choices) >= 2
        and [c["label"] for c in choices]
        == list("ABCDEFGH"[:len(choices)])
        and all(c["text"].strip() for c in choices)
    )

    bare_style = current.get("header_style") == "numbered"

    # A numbered line inside an unfinished explicit question
    # can be a list item, not another question.
    if not complete:
        if (
            bare_style
            and not choices
            and sequential
            and separated
        ):
            return True, True

        return False, sequential or (bare_style and separated)

    if number <= previous and not (
        number == 1 and new_page
    ):
        return False, False

    stem, inline = _inline_options(
        header.group(2).strip()
    )

    inline_run = bool(
        stem
        and len(inline) >= 2
        and all(c["text"] for c in inline)
    )

    has_choices = (
        inline_run
        or following_anchored_options(lines, index)
    )

    # Preserve the observed number, even if it is nonconsecutive.
    if has_choices:
        return True, not sequential or not bare_style

    # Retain legacy sequential numbering when supported
    # by numbering style or document separation.
    if sequential and (bare_style or separated):
        return True, True

    if number == 1 and new_page:
        return True, True

    # Weak boundary: preserve content in the existing question.
    return False, True


def _starts_complete_option_restart(
    lines: list[str],
    start: int,
) -> bool:
    """Detect a second A-D run after a completed question."""

    expected = ord("A")

    for raw in lines[start:start + 5]:
        line = _clean_line(raw)

        if not line or _is_noise(line):
            continue

        if QUESTION_START.match(line) or SECTION_START.match(line):
            return False

        label = chr(expected)
        before, inline = _inline_options(line, label)

        if inline and not before:
            seen = [
                choice["label"]
                for choice in inline
            ]
        else:
            single = _match_option(line)

            if single is None or single[0] != label:
                return False

            seen = [single[0]]

        expected_labels = [
            chr(value)
            for value in range(expected, expected + len(seen))
        ]

        if seen != expected_labels:
            return False

        expected += len(seen)

        if expected == ord("E"):
            return True

        if expected > ord("E"):
            return False

    return False


def _new_section(start: str) -> dict:
    start = re.sub(
        r"^\s*#{1,6}\s+",
        "",
        start,
    ).strip()

    return {
        "instruction": start,
        "passage": [],
        "reading": bool(
            re.match(r"^(?:Read|Đọc)\b", start, re.I)
        ),
        "instruction_complete": start.rstrip("*_ ").endswith("."),
        "collecting": True,
    }


def _append_section_line(
    section: dict,
    line: str,
) -> None:
    if not section["instruction_complete"]:
        section["instruction"] += "\n" + line

        if line.rstrip("*_ ").endswith("."):
            section["instruction_complete"] = True

    elif section["reading"]:
        section["passage"].append(line)

    else:
        section["instruction"] += "\n" + line


def _finish_question(
    item: dict,
    slug: str,
) -> dict:
    prompt = item["prompt"].strip()
    choices = item["options"]
    instruction = item["section_instruction"]
    passage = item["shared_passage"]
    marker_labels = item["reference_labels"]

    underline_identification = bool(
        re.search(
            r"underlined\s+part\s+that\s+needs\s+correction",
            instruction,
            re.I,
        )
    )

    if (
        underline_identification
        and set(marker_labels) == set("ABCD")
        and not choices
    ):
        choices = [
            {
                "label": label,
                "text": (
                    f"Vị trí {label} "
                    "(xem phần gạch chân trên PDF gốc)"
                ),
            }
            for label in "ABCD"
        ]

    labels = [
        choice["label"]
        for choice in choices
    ]

    expected = [
        chr(ord("A") + index)
        for index in range(len(labels))
    ]

    combined_text = prompt + "\n" + "\n".join(
        choice["text"]
        for choice in choices
    )

    has_underline_markers = bool(
        re.search(
            r"\\underline|<u(?:\s[^>]*)?>|\u0332",
            combined_text,
            re.I,
        )
    )

    recovered_missing_header = item.get(
        "recovered_missing_header",
        False,
    )

    requires_source_image = (
        recovered_missing_header
        or item.get("ambiguous_inline", False)
        or item.get("ambiguous_numbered", False)
        or underline_identification
        or (
            "underlined" in instruction.lower()
            and not has_underline_markers
        )
    )

    if (
        re.search(
            r"underlined\s+part\s+is\s+pronounced",
            instruction,
            re.I,
        )
        and len(choices) == 4
        and any(
            not re.search(
                r"\\underline|<u(?:\s[^>]*)?>|\u0332",
                choice["text"],
                re.I,
            )
            for choice in choices
        )
    ):
        requires_source_image = True

    asks_for_four = bool(
        re.search(
            r"A,?\s+B,?\s+C,?\s+(?:or\s+)?D",
            instruction,
            re.I,
        )
    )

    needs_review = bool(
        (asks_for_four and len(choices) != 4)
        or item["uncertain"]
        or (len(prompt) < 12 and not instruction)
        or len(choices) == 1
        or labels != expected
        or any(
            not choice["text"].strip()
            for choice in choices
        )
        or (
            not choices
            and not FILL_IN_HINT.search(prompt)
        )
        or requires_source_image
    )

    return {
        "composite_id": f"{slug}_Q{item['number']:02d}",
        "question_id": item["number"],
        "page_number": item["page_number"],
        "type": "mcp" if choices else "fill_in",
        "multiple_choice": False,
        "question_content": _block(prompt),
        "explanation_content": [],
        "mcp_options": [
            {
                "label": choice["label"],
                "content": _block(choice["text"]),
                "is_correct": False,
                "order_index": index,
            }
            for index, choice in enumerate(choices)
        ],
        "match_pairs": [],
        "fill_in_answers": [],
        "parse_fallback": needs_review,
        "section_instruction": instruction,
        "shared_passage": passage,
        "requires_source_image": requires_source_image,
        "parser_warning": (
            "PaddleOCR không nhận diện được dòng tiêu đề của câu này; "
            "hãy đối chiếu PDF gốc."
            if recovered_missing_header
            else (
                "Có nhiều cách phân tách nhãn lựa chọn; "
                "cần đối chiếu PDF gốc."
                if item.get("ambiguous_inline")
                else (
                    "Ranh giới câu hỏi đánh số chưa chắc chắn; "
                    "cần đối chiếu PDF gốc."
                    if item.get("ambiguous_numbered")
                    else None
                )
            )
        ),
    }


def parse_questions(
    markdown: str,
    exam_name: str,
) -> list[dict]:
    return parse_questions_by_pages(
        [markdown],
        exam_name,
    )


def parse_questions_by_pages(
    page_texts: list[str],
    exam_name: str,
) -> list[dict]:
    """Parse ordered OCR pages without database or network operations."""

    page_texts = _strip_answer_key_pages(page_texts)

    groups: list[dict] = []
    current: dict | None = None
    current_option: dict | None = None
    section: dict | None = None

    in_code_fence = False
    previous_blank = False
    ended = False

    after_completed_options: list[str] = []

    def append(text: str) -> None:
        if current is None:
            return

        target = (
            current_option
            if current_option is not None
            else current
        )

        field = (
            "text"
            if current_option is not None
            else "prompt"
        )

        target[field] = (
            (target[field] + "\n" + text).strip()
            if target[field]
            else text
        )

        if (
            current_option is not None
            and [
                item["label"]
                for item in current["options"]
            ] == list("ABCD")
            and current_option["label"] == "D"
        ):
            after_completed_options.append(text)

    def add_option(
        label: str,
        content: str,
    ) -> None:
        nonlocal current_option

        if current is None:
            return

        if any(
            choice["label"] == label
            for choice in current["options"]
        ):
            current["uncertain"] = True
            append(f"{label}. {content}")
            return

        current_option = {
            "label": label,
            "text": content,
        }

        current["options"].append(current_option)

        if (
            label == "D"
            and [
                item["label"]
                for item in current["options"]
            ] == list("ABCD")
        ):
            after_completed_options.clear()

    for page_number, page_text in enumerate(
        page_texts,
        start=1,
    ):
        if ended:
            break

        page_text = page_text or ""

        logical_lines = [
            part
            for raw in page_text.splitlines()
            for part in _split_embedded_directive(raw)
        ]

        for line_index, raw_line in enumerate(logical_lines):
            line = _clean_line(raw_line)

            if not line:
                previous_blank = True
                continue

            # Protect code before checking document boundaries.
            if line.startswith(CODE_FENCE):
                in_code_fence = not in_code_fence
                append(line)
                continue

            if in_code_fence:
                append(line)
                continue

            if EXAM_END.fullmatch(line):
                ended = True
                current = None
                current_option = None
                break

            if _is_noise(line):
                if _content_table_separator(
                    logical_lines,
                    line_index,
                ):
                    if (
                        section is not None
                        and section["collecting"]
                    ):
                        _append_section_line(section, line)
                    else:
                        append(line)

                    previous_blank = False

                continue

            # A directive after an empty question heading
            # may actually be the question's own stem.
            if SECTION_START.match(line) and not (
                current is not None
                and not current["prompt"]
                and not current["options"]
            ):
                section = _new_section(line)

                current = None
                current_option = None

                after_completed_options.clear()
                previous_blank = False

                continue

            explicit = QUESTION_START.match(line)

            numbered = (
                NUMBERED_START.match(line)
                if explicit is None
                else None
            )

            boundary_review = False

            if numbered is not None and current is not None:
                accept, boundary_review = _numbered_boundary(
                    current,
                    numbered,
                    logical_lines,
                    line_index,
                    page_number,
                    previous_blank,
                )

                if not accept:
                    if boundary_review:
                        current["ambiguous_numbered"] = True

                    numbered = None

            header = explicit or numbered

            if header is not None:
                if section is not None:
                    section["collecting"] = False

                current = {
                    "number": int(header.group(1)),
                    "header_style": (
                        "explicit" if explicit else "numbered"
                    ),
                    "ambiguous_numbered": boundary_review,
                    "page_number": page_number,
                    "prompt": "",
                    "options": [],
                    "uncertain": False,
                    "section_instruction": (
                        section["instruction"]
                        if section
                        else ""
                    ),
                    "shared_passage": (
                        "\n".join(section["passage"])
                        if section
                        else ""
                    ),
                    "reference_labels": [],
                }

                groups.append(current)
                current_option = None
                after_completed_options.clear()

                prompt, inline = _inline_options(
                    header.group(2).strip()
                )

                if (
                    inline
                    and prompt
                    and following_anchored_options(
                        logical_lines,
                        line_index,
                    )
                ):
                    prompt = header.group(2).strip()
                    inline = []

                    current["ambiguous_inline"] = True

                current["prompt"] = prompt

                for choice in inline:
                    add_option(
                        choice["label"],
                        choice["text"],
                    )

                previous_blank = False
                continue

            if section is not None and section["collecting"]:
                _append_section_line(section, line)

                previous_blank = False
                continue

            if current is None:
                previous_blank = False
                continue

            if (
                "underlined part that needs correction"
                in current["section_instruction"].lower()
                and REFERENCE_MARKER_LINE.fullmatch(line)
            ):
                current["reference_labels"].extend(
                    line.split()
                )

                previous_blank = False
                continue

            if (
                [
                    item["label"]
                    for item in current["options"]
                ] == list("ABCD")
                and after_completed_options
                and _starts_complete_option_restart(
                    logical_lines,
                    line_index,
                )
            ):
                old = current
                d_choice = old["options"][-1]

                trailing = (
                    "\n" + "\n".join(after_completed_options)
                )

                if not d_choice["text"].endswith(trailing):
                    raise AssertionError(
                        "Option D recovery boundary was lost."
                    )

                d_choice["text"] = (
                    d_choice["text"][:-len(trailing)]
                )

                next_number = old["number"] + 1

                next_headers = [
                    QUESTION_START.match(
                        _clean_line(candidate)
                    )
                    for candidate in logical_lines[line_index + 1:]
                    if QUESTION_START.match(
                        _clean_line(candidate)
                    )
                ]

                if (
                    next_headers
                    and int(next_headers[0].group(1)) == next_number
                ):
                    d_choice["text"] += trailing

                else:
                    current = {
                        "number": next_number,
                        "page_number": page_number,
                        "prompt": "\n".join(
                            after_completed_options
                        ),
                        "options": [],
                        "uncertain": True,
                        "recovered_missing_header": True,
                        "section_instruction": (
                            old["section_instruction"]
                        ),
                        "shared_passage": old["shared_passage"],
                        "reference_labels": [],
                    }

                    groups.append(current)
                    current_option = None

                after_completed_options.clear()

            next_label = chr(
                ord("A") + len(current["options"])
            )

            before, inline = _inline_options(
                line,
                next_label,
            )

            if (
                inline
                and before
                and not current["options"]
                and following_anchored_options(
                    logical_lines,
                    line_index,
                )
            ):
                current["ambiguous_inline"] = True

                append(line)
                previous_blank = False

                continue

            if inline:
                if before:
                    append(before)

                for choice in inline:
                    add_option(
                        choice["label"],
                        choice["text"],
                    )

                previous_blank = False
                continue

            option = _match_option(line)

            if option:
                add_option(*option)
            else:
                append(line)

            previous_blank = False

    if not groups:
        # Preserve the existing fallback for pages
        # without recognizable question headings.
        for page_number, page_text in enumerate(
            page_texts,
            start=1,
        ):
            lines = [
                _clean_line(value)
                for value in (page_text or "").splitlines()
            ]

            lines = [
                value
                for index, value in enumerate(lines)
                if value and (
                    not _is_noise(value)
                    or _content_table_separator(lines, index)
                )
            ]

            if not lines or sum(map(len, lines)) < 20:
                continue

            prompt_parts: list[str] = []
            recovered: list[dict[str, str]] = []
            last_option: dict[str, str] | None = None

            for line in lines:
                next_label = chr(
                    ord("A") + len(recovered)
                )

                before, inline = _inline_options(
                    line,
                    next_label,
                )

                if inline:
                    if before:
                        if last_option is None:
                            prompt_parts.append(before)
                        else:
                            last_option["text"] += (
                                "\n" + before
                            )

                    recovered.extend(inline)
                    last_option = recovered[-1]

                    continue

                option = _match_option(line)

                if option and not any(
                    choice["label"] == option[0]
                    for choice in recovered
                ):
                    last_option = {
                        "label": option[0],
                        "text": option[1],
                    }

                    recovered.append(last_option)

                elif last_option is not None:
                    last_option["text"] += "\n" + line

                else:
                    prompt_parts.append(line)

            if sum(map(len, prompt_parts)) < 20:
                continue

            groups.append({
                "number": len(groups) + 1,
                "page_number": page_number,
                "prompt": "\n".join(prompt_parts),
                "options": recovered,
                "uncertain": True,
                "section_instruction": "",
                "shared_passage": "",
                "reference_labels": [],
            })

    slug = _slug(exam_name)

    return [
        _finish_question(item, slug)
        for item in groups
    ]