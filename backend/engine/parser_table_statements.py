"""Conservative, read-only extraction of true/false HTML table rows."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from html import unescape
from html.parser import HTMLParser

TABLE = re.compile(
    r"<table\b[^>]*>.*?</table\s*>",
    re.I | re.S,
)

TABLE_TAG = re.compile(
    r"</?table\b",
    re.I,
)

LABEL = re.compile(
    r"\s*([a-h])\)[ \t]*(\S[\s\S]*)"
)

FENCE = re.compile(
    r"^\s*(?:`{3,}|~{3,})",
    re.M,
)


def _fold(value: str) -> str:

    value = unicodedata.normalize(
        "NFKD",
        unescape(value)
        .casefold()
        .replace("đ", "d"),
    )

    return " ".join(
        "".join(
            c for c in value
            if not unicodedata.combining(c)
        ).split()
    )


class _Grid(HTMLParser):
    """Strict flat HTML table; retain exact cell fragments by offsets."""

    def __init__(self, source: str):

        super().__init__(
            convert_charrefs=False
        )

        self.source = source

        self.offsets = [
            0
        ] + [
            m.end()
            for m in re.finditer("\n", source)
        ]

        self.stack = []

        self.rows = []

        self.cell_start = None

        self.valid = True

        self.feed(source)

        self.close()

        if (
            self.stack
            or not self.rows
            or any(not row for row in self.rows)
        ):

            self.valid = False

    def _offset(self):

        line, column = self.getpos()

        return (
            self.offsets[line - 1] + column
        )

    def handle_starttag(self, tag, attrs):

        parent = (
            self.stack[-1]
            if self.stack
            else None
        )

        allowed = (
            (
                tag == "table"
                and parent is None
                and not self.rows
            )

            or (
                tag in {
                    "thead",
                    "tbody",
                    "tfoot",
                }
                and parent == "table"
            )

            or (
                tag == "tr"
                and parent in {
                    "table",
                    "thead",
                    "tbody",
                    "tfoot",
                }
            )

            or (
                tag in {"td", "th"}
                and parent == "tr"
            )
        )

        if not allowed:

            self.valid = False

            return

        if tag in {"td", "th"}:

            if any(
                k in {"rowspan", "colspan"}
                and v != "1"

                for k, v in attrs
            ):

                self.valid = False

            self.cell_start = (
                self._offset()
                + len(self.get_starttag_text())
            )

        elif tag == "tr":

            self.rows.append([])

        self.stack.append(tag)

    def handle_endtag(self, tag):

        if (
            not self.stack
            or self.stack[-1] != tag
        ):

            self.valid = False

            return

        if tag in {"td", "th"}:

            end = self._offset()

            self.rows[-1].append((
                self.cell_start,

                end,

                self.source[
                    self.cell_start:end
                ],
            ))

            self.cell_start = None

        self.stack.pop()

    def handle_startendtag(self, tag, attrs):

        self.valid = False

    def handle_data(self, data):

        if (
            self.cell_start is None
            and data.strip()
        ):

            self.valid = False

    def handle_entityref(self, name):

        if self.cell_start is None:

            self.valid = False

    def handle_charref(self, name):

        if self.cell_start is None:

            self.valid = False

    def handle_comment(self, data):

        self.valid = False

    def handle_decl(self, decl):

        self.valid = False

    def handle_pi(self, data):

        self.valid = False


def _location(
    source,
    pages,
    first_page,
    last_page,
):

    hits = []

    for page, text in enumerate(pages, 1):

        for match in re.finditer(
            re.escape(source),
            text,
        ):

            hits.append((
                page,
                match.start(),
                match.end(),
            ))

    if len(hits) != 1:

        return None

    page, start, end = hits[0]

    if not first_page <= page <= last_page:

        return None

    return {
        "page": page,

        "start_offset": start,

        "end_offset": end,
    }


def _analyse_table(
    source,
    pages,
    first_page,
    last_page,
    expected,
):

    row = {
        "role": "unresolved_table",

        "source_html": source,

        "source": _location(
            source,
            pages,
            first_page,
            last_page,
        ),

        "issues": [],

        "statements": [],
    }

    try:

        grid = _Grid(source)

    except (ValueError, AssertionError):

        row["issues"].append(
            "invalid_html"
        )

        return row

    if (
        not grid.valid
        or not row["source"]
    ):

        row["issues"].append(
            "invalid_grid_or_source"
        )

        return row

    header = [
        _fold(cell[2])
        for cell in grid.rows[0]
    ]

    response = {
        "dung",
        "sai",
        "true",
        "false",
    }

    if not any(
        x in response
        for x in header
    ):

        row["role"] = (
            "non_statement_table"
        )

        return row

    if not (
        len(header) == 3

        and header[0] in {
            "phat bieu",
            "menh de",
            "statement",
            "statements",
        }

        and set(header[1:]) in (
            {"dung", "sai"},
            {"true", "false"},
        )
    ):

        row["issues"].append(
            "ambiguous_header"
        )

        return row

    row["role"] = "statement_table"

    statements = []

    for cells in grid.rows[1:]:

        if (
            len(cells) != 3

            or any(
                unescape(c[2]).strip()

                for c in cells[1:]
            )
        ):

            row["issues"].append(
                "invalid_or_marked_response_cells"
            )

            return row

        start, end, raw = cells[0]

        match = LABEL.fullmatch(raw)

        if (
            not match
            or not unescape(match[2]).strip()
        ):

            row["issues"].append(
                "missing_label_or_content"
            )

            return row

        statements.append({
            "label": match[1],

            "content": match[2].rstrip(),

            "source_cell": {
                "start_offset": start,

                "end_offset": end,

                "source_html": raw,
            },

            "correct_answer": None,

            "order_index": len(statements),
        })

    labels = [
        s["label"]
        for s in statements
    ]

    if not expected or labels != expected:

        row["issues"].append(
            "unverified_label_sequence"
        )

        return row

    row["statements"] = statements

    return row


def build_table_statement_report(
    questions,
    pages,
    text_report,
):
    """Only consume questions explicitly deferred by the text engine."""

    by_id = {
        q["composite_id"]: i

        for i, q in enumerate(questions)
    }

    if len(by_id) != len(questions):

        raise ValueError(
            "Duplicate question identities"
        )

    seen = set()

    rows = []

    for decision in text_report["decisions"]:

        identity = decision["composite_id"]

        if (
            identity not in by_id
            or identity in seen
        ):

            raise ValueError(
                "Text report identity mismatch"
            )

        seen.add(identity)

        if decision["status"] != "deferred_table":

            continue

        i = by_id[identity]

        q = questions[i]

        expected = decision["expected_labels"]

        if (
            expected

            and expected
            != list("abcdefgh"[:len(expected)])
        ):

            raise ValueError(
                "Invalid expected labels"
            )

        row = {
            "composite_id": identity,

            "question_index": q.get(
                "question_index",
                i + 1,
            ),

            "expected_labels": list(expected),

            "status": "source_unresolved",

            "tables": [],
        }

        rows.append(row)

        first_page = q["page_number"]

        last_page = (
            questions[i + 1]["page_number"]

            if i + 1 < len(questions)

            else len(pages)
        )

        blocks = [
            b["value"]

            for b in q.get(
                "question_content",
                [],
            )

            if isinstance(
                b.get("value"),
                str,
            )
        ]

        matches = [
            m

            for block in blocks

            for m in TABLE.finditer(block)
        ]

        if (
            any(
                FENCE.search(b)
                for b in blocks
            )

            or sum(
                len(TABLE_TAG.findall(b))
                for b in blocks
            ) != 2 * len(matches)
        ):

            row["status"] = (
                "deferred_protected_or_malformed"
            )

            continue

        row["tables"] = [
            _analyse_table(
                m[0],
                pages,
                first_page,
                last_page,
                expected,
            )

            for m in matches
        ]

        candidates = [
            t

            for t in row["tables"]

            if t["role"] != "non_statement_table"
        ]

        if (
            len(candidates) == 1
            and candidates[0]["statements"]
        ):

            row["status"] = "bounded"

        else:

            for table in row["tables"]:

                table["statements"] = []

            row["status"] = (
                "unresolved_table_role_or_structure"
            )

    tables = [
        t

        for row in rows

        for t in row["tables"]
    ]

    return {
        "schema_version": 1,

        "source": (
            "question_content_and_normalized_page_texts"
        ),

        "total_deferred_questions": len(rows),

        "statuses": dict(
            Counter(
                r["status"]
                for r in rows
            )
        ),

        "statement_tables": sum(
            t["role"] == "statement_table"

            for t in tables
        ),

        "preserved_non_statement_tables": sum(
            t["role"] == "non_statement_table"

            for t in tables
        ),

        "bounded_statements": sum(
            len(t["statements"])

            for t in tables
        ),

        "decisions": rows,
    }