"""Read-only rich text, Unicode and code diagnostics."""
from __future__ import annotations

import re
import unicodedata as ud

from collections import Counter
from html.parser import HTMLParser


FORMAT_TAGS = {
    "b": "bold",
    "strong": "bold",
    "i": "italic",
    "em": "italic",
    "u": "underline",
    "s": "strikethrough",
    "del": "strikethrough",
    "sub": "subscript",
    "sup": "superscript",
    "div": "container",
    "p": "container",
    "span": "container",
}

ALIGNMENTS = {
    "left",
    "right",
    "center",
    "justify",
    "start",
    "end",
}

BIDI_CONTROLS = {
    "\u061c",
    "\u200e",
    "\u200f",
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
}

MATH_CANDIDATE = re.compile(
    r"\\(?:frac|dfrac|tfrac|sqrt|sum|prod|int|"
    r"vec|overset|underset|xrightarrow|"
    r"xleftarrow|begin|end|mathrm|mathbf|"
    r"alpha|beta|gamma|theta|pi)"
    r"(?![A-Za-z])"
    r"|[_^]\{[^{}\n]+\}"
)

FENCE = re.compile(
    r"^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)"
)

INLINE_CODE = re.compile(r"^(`+)")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def analyse_unicode(source):
    features = []
    scripts = Counter()
    issues = set()

    for index, char in enumerate(source):
        decomposition = ud.decomposition(char)
        category = ud.category(char)
        kinds = []

        if decomposition.startswith("<sub>"):
            kinds.append("subscript")
            scripts["subscript"] += 1

        if decomposition.startswith("<super>"):
            kinds.append("superscript")
            scripts["superscript"] += 1

        if category.startswith("M"):
            kinds.append("combining_mark")

        if char == "\ufffd":
            kinds.append("replacement_character")
            issues.add("unicode_replacement_character")

        if char in BIDI_CONTROLS:
            kinds.append("bidi_control")
            issues.add("bidi_control_requires_review")

        elif category == "Cf":
            kinds.append("format_character")

        if (
            category == "Cc"
            and char not in "\n\r\t"
        ):
            kinds.append("control_character")
            issues.add("unexpected_control_character")

        if category == "Cs":
            kinds.append("surrogate")
            issues.add("invalid_unicode_surrogate")

        if kinds:
            features.append({
                "offset": index,
                "character": char,
                "codepoint": f"U+{ord(char):04X}",
                "name": ud.name(char, "UNNAMED"),
                "kinds": kinds,
            })

    nfc_equal = (
        ud.normalize("NFC", source) == source
    )

    nfkc_equal = (
        ud.normalize("NFKC", source) == source
    )

    if not nfc_equal:
        issues.add("non_nfc_source")

    return {
        "source_length": len(source),
        "nfc_equal": nfc_equal,
        "nfkc_equal": nfkc_equal,
        "script_counts": dict(scripts),
        "features": features,
        "issues": sorted(issues),
    }


class _TagReader(HTMLParser):
    def __init__(self):
        super().__init__(
            convert_charrefs=False
        )
        self.events = []
        self.extra_content = False

    def handle_starttag(self, tag, attrs):
        self.events.append(
            ("start", tag, attrs)
        )

    def handle_endtag(self, tag):
        self.events.append(
            ("end", tag, [])
        )

    def handle_startendtag(self, tag, attrs):
        self.events.append(
            ("self_closing", tag, attrs)
        )

    def handle_data(self, data):
        if data:
            self.extra_content = True

    def handle_comment(self, data):
        self.extra_content = True

    def handle_decl(self, decl):
        self.extra_content = True

    def handle_pi(self, data):
        self.extra_content = True


def _parse_tag(source):
    reader = _TagReader()

    reader.feed(source)
    reader.close()

    if (
        reader.extra_content
        or len(reader.events) != 1
    ):
        return None

    event, tag, attrs = reader.events[0]

    return {
        "event": event,
        "tag": tag,
        "attributes": [
            list(a)
            for a in attrs
        ],
    }


def _style_metadata(attrs):
    metadata = {}
    issues = []

    seen = set()

    for name, value in attrs:
        if name in seen:
            issues.append(
                "duplicate_markup_attribute"
            )

        seen.add(name)

        if name.startswith("on"):
            issues.append(
                "event_handler_attribute"
            )

        elif name == "style":
            if value is None:
                issues.append(
                    "missing_style_value"
                )
                continue

            properties = set()

            for declaration in value.split(";"):
                if not declaration.strip():
                    continue

                key, colon, val = (
                    declaration.partition(":")
                )

                key = key.strip().lower()
                val = val.strip().lower()

                if not colon:
                    issues.append(
                        "malformed_style_declaration"
                    )
                    continue

                if key in properties:
                    issues.append(
                        "duplicate_style_property"
                    )

                    if key == "text-align":
                        metadata.pop(
                            "text_align",
                            None,
                        )

                    continue

                properties.add(key)

                if (
                    key == "text-align"
                    and val in ALIGNMENTS
                ):
                    metadata["text_align"] = val

                else:
                    issues.append(
                        "unverified_style_property:"
                        + key
                    )

        elif name not in {"class", "id", "title"}:
            issues.append(
                "unverified_markup_attribute:"
                + name
            )

    if sum(
        name == "style"
        for name, _ in attrs
    ) > 1:
        metadata.clear()

    return metadata, sorted(set(issues))


def analyse_markup(blocks):
    events = []
    spans = []
    stack = []
    issues = []
    line_breaks = []

    def issue(code, block_id):
        issues.append({
            "code": code,
            "block_id": block_id,
        })

    for block in blocks:
        if block["type"] != "markup":
            continue

        identity = block["block_id"]

        parsed = _parse_tag(
            block["source_text"]
        )

        if parsed is None:
            issue(
                "unresolved_markup",
                identity,
            )
            continue

        tag = parsed["tag"]
        event = parsed["event"]

        metadata, warnings = (
            _style_metadata(
                parsed["attributes"]
            )
        )

        for warning in warnings:
            issue(warning, identity)

        row = {
            "block_id": identity,
            "source_text": block["source_text"],
            "start_offset": block["start_offset"],
            "end_offset": block["end_offset"],
            **parsed,
            "style_metadata": metadata,
        }

        events.append(row)

        if (
            tag == "br"
            and event in {
                "start",
                "self_closing",
            }
        ):
            line_breaks.append(identity)
            continue

        if tag not in FORMAT_TAGS:
            issue(
                "unsupported_markup_tag:" + tag,
                identity,
            )
            continue

        if event == "self_closing":
            issue(
                "unsupported_self_closing_markup",
                identity,
            )
            continue

        if event == "start":
            stack.append(row)
            continue

        if not stack:
            issue(
                "unexpected_closing_tag:" + tag,
                identity,
            )
            continue

        if stack[-1]["tag"] != tag:
            issue(
                "mismatched_closing_tag:" + tag,
                identity,
            )

            for opening in stack:
                issue(
                    "unresolved_opening_tag:"
                    + opening["tag"],
                    opening["block_id"],
                )

            stack.clear()
            continue

        opening = stack.pop()

        spans.append({
            "span_id": (
                opening["block_id"] + ":FORMAT"
            ),

            "tag": tag,

            "format": FORMAT_TAGS[tag],

            "opening_block_id": (
                opening["block_id"]
            ),

            "closing_block_id": identity,

            "start_offset": (
                opening["start_offset"]
            ),

            "end_offset": block["end_offset"],

            "content_start_offset": (
                opening["end_offset"]
            ),

            "content_end_offset": (
                block["start_offset"]
            ),

            "style_metadata": (
                opening["style_metadata"]
            ),
        })

    for opening in stack:
        issue(
            "unclosed_markup_tag:"
            + opening["tag"],
            opening["block_id"],
        )

    spans.sort(
        key=lambda span: (
            span["start_offset"],
            -span["end_offset"],
        )
    )

    return {
        "status": (
            "requires_review"
            if issues
            else "checks_passed"
        ),

        "events": events,

        "formatting_spans": spans,

        "line_breaks": line_breaks,

        "issues": issues,
    }


def _code_lines(body):
    lines = body.splitlines()

    return {
        "line_count": len(lines),

        "nonempty_line_count": sum(
            bool(line.strip())
            for line in lines
        ),

        "indentation": [
            re.match(
                r"[ \t]*",
                line,
            )[0]
            for line in lines
        ],

        "contains_tabs": "\t" in body,
    }


def analyse_code(
    source,
    tokenizer_issues=(),
):
    issues = set(tokenizer_issues)

    kind = "unresolved"
    language = None
    info = None
    body = None
    delimiter = None
    lo = hi = None

    fence = FENCE.match(source)

    if (
        fence
        and "\n" in source
    ):
        kind = "fenced"

        delimiter = fence[1]

        info = fence[2].strip()

        if info:
            hint = info.split()[0]

            if re.fullmatch(
                r"[A-Za-z0-9_+#.-]{1,32}",
                hint,
            ):
                language = hint

            else:
                issues.add(
                    "unverified_language_hint"
                )

        lo = fence.end() + 1

        close = re.compile(
            r"^[ \t]{0,3}"
            + re.escape(delimiter[0])
            + "{"
            + str(len(delimiter))
            + r",}[ \t]*\r?\Z",
            re.M,
        )

        ending = close.search(
            source,
            lo,
        )

        if ending:
            hi = ending.start()

        else:
            hi = len(source)

            issues.add(
                "unclosed_code_fence"
            )

        body = source[lo:hi]

    else:
        inline = INLINE_CODE.match(source)

        if inline:
            kind = "inline"

            delimiter = inline[1]

            lo = len(delimiter)

            hi = len(source) - len(delimiter)

            if (
                hi < lo
                or not source.endswith(delimiter)
                or (
                    hi > lo
                    and source[hi - 1] == "`"
                )
            ):
                hi = len(source)

                issues.add(
                    "unclosed_inline_code"
                )

            body = source[lo:hi]

        else:
            issues.add(
                "unsupported_code_delimiter"
            )

    if body is not None and not body.strip():
        issues.add("empty_code_body")

    return {
        "kind": kind,

        "delimiter": delimiter,

        "language_hint": language,

        "info_string": info,

        "body": body,

        "body_start_offset": lo,

        "body_end_offset": hi,

        "line_metadata": (
            _code_lines(body)
            if body is not None
            else None
        ),

        "issues": sorted(issues),

        "status": (
            "requires_review"
            if issues
            else "checks_passed"
        ),
    }


def analyse_text_block(block):
    source = block["source_text"]

    unicode_report = analyse_unicode(source)

    candidates = [
        {
            "start_offset": (
                block["start_offset"] + m.start()
            ),

            "end_offset": (
                block["start_offset"] + m.end()
            ),

            "source_text": m[0],
        }

        for m in MATH_CANDIDATE.finditer(
            source
        )
    ]

    issues = list(
        unicode_report["issues"]
    )

    if candidates:
        issues.append(
            "possible_undelimited_math"
        )

    return {
        "block_id": block["block_id"],

        "source_text": source,

        "start_offset": block["start_offset"],

        "end_offset": block["end_offset"],

        "unicode": unicode_report,

        "math_candidates": candidates,

        "issues": sorted(set(issues)),
    }


def build_rich_content_report(
    fields,
    tables,
):
    inputs = [
        {
            "owner_id": field["owner_id"],

            "scope": field["scope"],

            "blocks": field["blocks"],
        }

        for field in fields
    ]

    for table in tables:
        for cell in table["cells"]:
            inputs.append({
                "owner_id": cell["cell_id"],

                "scope": "table_cell",

                "blocks": cell["blocks"],
            })

    text_rows = []
    markup_rows = []
    code_rows = []

    seen_owners = set()
    seen_blocks = set()

    block_types = Counter()
    issue_counts = Counter()
    script_counts = Counter()

    for field in inputs:
        owner = field["owner_id"]
        scope = field["scope"]
        blocks = field["blocks"]

        _require(
            owner not in seen_owners,
            "Duplicate rich content owner",
        )

        seen_owners.add(owner)

        cursor = 0

        for block in blocks:
            identity = block["block_id"]

            _require(
                identity not in seen_blocks,

                "Duplicate rich content block",
            )

            seen_blocks.add(identity)

            lo = block["start_offset"]
            hi = block["end_offset"]

            _require(
                lo == cursor
                and hi > lo
                and hi - lo
                == len(block["source_text"]),

                "Invalid rich content partition",
            )

            cursor = hi

            kind = block["type"]

            block_types[kind] += 1

            if kind == "text":
                row = analyse_text_block(
                    block
                )

                text_rows.append({
                    "owner_id": owner,
                    "scope": scope,
                    **row,
                })

                script_counts.update(
                    row["unicode"][
                        "script_counts"
                    ]
                )

                issue_counts.update(
                    row["issues"]
                )

            elif (
                kind == "code"

                or (
                    kind == "unknown"
                    and any(
                        issue in {
                            "unclosed_inline_code",
                            "unclosed_code_fence",
                        }
                        for issue in block["issues"]
                    )
                )
            ):
                row = analyse_code(
                    block["source_text"],

                    block["issues"],
                )

                code_rows.append({
                    "owner_id": owner,

                    "scope": scope,

                    "block_id": identity,

                    "source_text": (
                        block["source_text"]
                    ),

                    "start_offset": lo,

                    "end_offset": hi,

                    **row,
                })

                issue_counts.update(
                    row["issues"]
                )

        if any(
            b["type"] == "markup"
            for b in blocks
        ):
            markup = analyse_markup(
                blocks
            )

            markup_rows.append({
                "owner_id": owner,

                "scope": scope,

                **markup,
            })

            issue_counts.update(
                row["code"]

                for row in markup["issues"]
            )

    spans = [
        span

        for row in markup_rows

        for span in row["formatting_spans"]
    ]

    return {
        "schema_version": 1,

        "unicode_database_version": (
            ud.unidata_version
        ),

        "total_fields": len(inputs),

        "total_input_blocks": len(seen_blocks),

        "block_types": dict(block_types),

        "total_text_blocks": len(text_rows),

        "total_markup_blocks": (
            block_types["markup"]
        ),

        "total_markup_fields": len(markup_rows),

        "total_formatting_spans": len(spans),

        "formatting_tags": dict(
            Counter(
                span["tag"]
                for span in spans
            )
        ),

        "formatting_types": dict(
            Counter(
                span["format"]
                for span in spans
            )
        ),

        "total_code_candidates": len(code_rows),

        "unicode_script_blocks": sum(
            bool(
                row["unicode"]["script_counts"]
            )

            for row in text_rows
        ),

        "unicode_script_counts": (
            dict(script_counts)
        ),

        "non_nfc_blocks": sum(
            not row["unicode"]["nfc_equal"]

            for row in text_rows
        ),

        "non_nfkc_blocks": sum(
            not row["unicode"]["nfkc_equal"]

            for row in text_rows
        ),

        "replacement_characters": sum(
            row["source_text"].count("\ufffd")

            for row in text_rows
        ),

        "undelimited_math_blocks": sum(
            bool(row["math_candidates"])

            for row in text_rows
        ),

        "issues": dict(issue_counts),

        "text_decisions": text_rows,

        "markup_decisions": markup_rows,

        "code_decisions": code_rows,
    }