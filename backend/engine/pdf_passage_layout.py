from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Sequence


_ADAPTED_RE = re.compile(r"^\(Adapted from.*\)$", re.IGNORECASE)
_SECTION_RE = re.compile(
    r"^(PHẦN\s+[IVXLC]+\.?|PART\s+\d+\.?|Read the following|Read the passage|Mark the letter|In each question)",
    re.IGNORECASE,
)
_QUESTION_TRAIL_RE = re.compile(
    r"^(The word .*|The phrase .*|According to the passage.*|What does .*|What can be inferred.*|Which of the following.*|The main idea of the passage.*|The passage mainly discusses.*|The underlined part.*|The word .* refers to.*|The word .* is closest in meaning to.*|The word .* is OPPOSITE in meaning to.*)$",
    re.IGNORECASE,
)
_APPENDIX_RE = re.compile(
    r"(\[Bảng phụ lục.*?$|Mã đề:.*?$|<table.*?$|<tr>.*?$|<td.*?$|</table>.*?$|Biên tập:.*?$|- Thí sinh không được sử dụng tài liệu.*?$|- Giám thị không giải thích gì thêm.*?$)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
_MARKDOWN_HEADER_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_MULTI_NL_RE = re.compile(r"\n{3,}")
_SPACES_RE = re.compile(r"[ \t]+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,.;:!?])")
_HTML_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"</?(div|span|p|strong|em|sub|sup)[^>]*>", re.IGNORECASE)
_TABLE_RE = re.compile(r"<table.*?</table>", re.IGNORECASE | re.DOTALL)
_CONTROL_LINE_RE = re.compile(
    r"^(-\s*Thí sinh.*|-+\s*Giám thị.*|Câu hỏi cần đối chiếu PDF.*|Nhận diện đáp án được đánh dấu đỏ.*|Tạo ảnh câu hỏi.*)$",
    re.IGNORECASE,
)


@dataclass
class PassageLayoutResult:
    instruction: str
    passage_paragraphs: List[str]
    trailing_question: str
    source_line: str


def _strip_html(text: str) -> str:
    text = _HTML_BR_RE.sub("\n", text or "")
    text = _TABLE_RE.sub("", text)
    text = _HTML_TAG_RE.sub("", text)
    return text


def _normalize_line_text(text: str) -> str:
    text = _strip_html(text)
    text = _APPENDIX_RE.sub("", text)
    text = _MARKDOWN_HEADER_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    text = _SPACES_RE.sub(" ", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def sanitize_option_text(text: str) -> str:
    text = _normalize_line_text(text)
    if not text:
        return ""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _CONTROL_LINE_RE.match(line):
            continue
        if _SECTION_RE.match(line):
            continue
        if line.startswith("[Hình ảnh:"):
            continue
        lines.append(line)
    cleaned = " ".join(lines)
    cleaned = _SPACES_RE.sub(" ", cleaned).strip()
    return cleaned


def split_instruction_and_body(text: str) -> tuple[str, str]:
    text = _normalize_line_text(text)
    if not text:
        return "", ""

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines:
        return "", ""

    instruction_lines: List[str] = []
    body_lines: List[str] = []

    body_started = False
    for line in lines:
        if not body_started and _SECTION_RE.match(line):
            instruction_lines.append(line)
            continue
        if not body_started and (
            line.startswith("[")
            or re.match(r"^(A|B|C|D)\.", line)
            or re.match(r"^\(\d+\)", line)
            or len(line) > 40
        ):
            body_started = True

        if body_started:
            body_lines.append(line)
        else:
            instruction_lines.append(line)

    return "\n".join(instruction_lines).strip(), "\n".join(body_lines).strip()


def _paragraphize(body: str) -> List[str]:
    if not body:
        return []

    raw_lines = [line.strip() for line in body.split("\n")]
    paragraphs: List[str] = []
    buffer: List[str] = []

    def flush() -> None:
        nonlocal buffer
        if not buffer:
            return
        paragraph = " ".join(buffer)
        paragraph = _SPACES_RE.sub(" ", paragraph).strip()
        if paragraph:
            paragraphs.append(paragraph)
        buffer = []

    for line in raw_lines:
        if not line:
            flush()
            continue
        if _CONTROL_LINE_RE.match(line):
            continue
        if _SECTION_RE.match(line):
            continue
        if _ADAPTED_RE.match(line):
            flush()
            paragraphs.append(line)
            continue
        if _QUESTION_TRAIL_RE.match(line):
            flush()
            paragraphs.append(line)
            continue

        # Nếu line kết thúc rõ ràng một đoạn, ưu tiên xuống đoạn
        if (
            buffer
            and (
                buffer[-1].endswith(".")
                or buffer[-1].endswith(":")
                or buffer[-1].endswith("?")
                or buffer[-1].endswith("!")
            )
            and (
                line[:1].isupper()
                or line.startswith('"')
                or line.startswith("(")
            )
            and len(buffer[-1]) > 60
        ):
            flush()

        buffer.append(line)

    flush()
    return paragraphs


def analyse_passage_layout(text: str) -> PassageLayoutResult:
    instruction, body = split_instruction_and_body(text)
    parts = _paragraphize(body)

    source_line = ""
    trailing_question = ""
    passage_paragraphs: List[str] = []

    for idx, part in enumerate(parts):
        if _ADAPTED_RE.match(part):
            source_line = part
            tail = parts[idx + 1 :]
            if tail and _QUESTION_TRAIL_RE.match(tail[0]):
                trailing_question = tail[0]
                passage_paragraphs = parts[:idx]
            else:
                passage_paragraphs = parts[: idx + 1]
            break

    if not passage_paragraphs:
        if parts and _QUESTION_TRAIL_RE.match(parts[-1]):
            trailing_question = parts[-1]
            passage_paragraphs = parts[:-1]
        else:
            passage_paragraphs = parts

    if source_line and source_line not in passage_paragraphs:
        passage_paragraphs.append(source_line)

    cleaned_paragraphs: List[str] = []
    for part in passage_paragraphs:
        if not part:
            continue
        if _CONTROL_LINE_RE.match(part):
            continue
        cleaned_paragraphs.append(part)

    return PassageLayoutResult(
        instruction=instruction.strip(),
        passage_paragraphs=cleaned_paragraphs,
        trailing_question=trailing_question.strip(),
        source_line=source_line.strip(),
    )


def reflow_question_text(text: str) -> str:
    """
    Chuẩn hoá text để UI dễ render:
    - instruction tách riêng
    - passage thành nhiều đoạn
    - trailing question tách khỏi passage
    """
    layout = analyse_passage_layout(text)

    blocks: List[str] = []
    if layout.instruction:
        blocks.append(layout.instruction)
    if layout.passage_paragraphs:
        blocks.extend(layout.passage_paragraphs)
    if layout.trailing_question:
        blocks.append(layout.trailing_question)

    blocks = [b.strip() for b in blocks if b and b.strip()]
    return "\n\n".join(blocks).strip()


def sanitize_question_blocks(blocks: Sequence[dict]) -> List[dict]:
    """
    Dùng ở parser_production_model trước khi trả content ra frontend.
    Chỉ xử lý block text/latex/string, giữ nguyên các block image.
    """
    cleaned: List[dict] = []

    for block in blocks:
        if not isinstance(block, dict):
            continue

        block_type = str(block.get("type") or "").strip().lower()
        value = block.get("value")

        if block_type in {"image", "img"}:
            cleaned.append(block)
            continue

        if value is None:
            continue

        text_value = str(value)
        if block_type in {"text", "latex", ""}:
            normalized = reflow_question_text(text_value)
            if normalized:
                new_block = dict(block)
                new_block["value"] = normalized
                new_block["type"] = block_type or "text"
                cleaned.append(new_block)
            continue

        cleaned.append(block)

    return cleaned