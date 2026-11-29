"""Read-only table analysis: strict HTML subset, source offsets and cell content."""
from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser

from .parser_content_blocks import tokenize_content
from .parser_formula_content import build_formula_report

GROUPS = {"thead", "tbody", "tfoot"}
CELLS = {"td", "th"}
STRUCTURAL = GROUPS | CELLS | {"table", "tr"}
MAX_ROWS = 256
MAX_COLUMNS = 256
MAX_SLOTS = 65536


class TableIssue(ValueError):
    pass


class _Reader(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [
            m.end()
            for m in re.finditer("\n", source)
        ]
        self.stack = []
        self.rows = []
        self.groups = []
        self.group = 0
        self.cell = None
        self.finished = False

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1] if self.stack else None

        if self.cell is not None:
            if tag in STRUCTURAL:
                raise TableIssue(
                    "nested_or_malformed_table"
                )
            return

        if (
            tag == "table"
            and parent is None
            and not self.finished
        ):
            pass

        elif tag in GROUPS and parent == "table":
            self.group += 1

        elif tag == "tr" and parent in GROUPS | {"table"}:
            if len(self.rows) >= MAX_ROWS:
                raise TableIssue("table_size_limit")

            self.rows.append([])
            self.groups.append(self.group)

        elif tag in CELLS and parent == "tr":
            spans = {}

            for name, value in attrs:
                if name not in {"rowspan", "colspan"}:
                    continue

                if (
                    name in spans
                    or value is None
                    or not re.fullmatch(
                        r"[0-9]{1,3}",
                        value,
                    )
                    or not 1 <= int(value) <= MAX_COLUMNS
                ):
                    raise TableIssue(
                        "unsupported_cell_span"
                    )

                spans[name] = int(value)

            self.cell = {
                "tag": tag,

                "rowspan": spans.get("rowspan", 1),

                "colspan": spans.get("colspan", 1),

                "start_offset": (
                    self.source_offset()
                    + len(self.get_starttag_text())
                ),
            }

        else:
            raise TableIssue(
                "unsupported_table_structure"
            )

        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if self.cell is None or tag in STRUCTURAL:
            raise TableIssue(
                "unsupported_self_closing_tag"
            )

    def handle_endtag(self, tag):
        if self.cell is not None and tag not in STRUCTURAL:
            return

        if not self.stack or self.stack[-1] != tag:
            raise TableIssue("mismatched_table_tag")

        self.stack.pop()

        if tag in CELLS:
            cell = self.cell

            cell["end_offset"] = self.source_offset()

            cell["source_html"] = self.source[
                cell["start_offset"]:cell["end_offset"]
            ]

            self.rows[-1].append(cell)

            self.cell = None

        elif tag == "table":
            self.finished = True

        elif tag in GROUPS:
            self.group += 1

    def handle_data(self, data):
        if self.cell is None and data.strip():
            raise TableIssue(
                "unexpected_text_outside_cell"
            )

    def handle_entityref(self, name):
        self.handle_data("&" + name)

    def handle_charref(self, name):
        self.handle_data("&#" + name)

    def handle_decl(self, decl):
        raise TableIssue(
            "unsupported_html_declaration"
        )

    def handle_pi(self, data):
        raise TableIssue(
            "unsupported_html_declaration"
        )

    def unknown_decl(self, data):
        raise TableIssue(
            "unsupported_html_declaration"
        )

    def parse(self):
        self.feed(self.source)
        self.close()

        if (
            self.stack
            or not self.finished
            or not self.rows
        ):
            raise TableIssue("incomplete_table")

        return self.rows, self.groups


def analyse_table(block):
    source = block["source_text"]
    identity = block["block_id"]

    result = {
        "table_id": identity,

        "source_text": source,

        "status": "unresolved",

        "issues": [],

        "row_count": 0,

        "column_count": 0,

        "cells": [],

        "grid": [],

        "role": "unclassified",

        "statement_links": [],

        "source_location": None,
    }

    try:
        if not re.match(
            r"\s*<table(?=[\s>])",
            source,
            re.I,
        ):
            raise TableIssue(
                "unsupported_table_format"
            )

        if block["issues"]:
            raise TableIssue(
                "unresolved_tokenizer_table"
            )

        rows, groups = _Reader(source).parse()

        occupied = {}
        cells = []

        for r, row in enumerate(rows):
            col = 0

            for raw in row:
                while (r, col) in occupied:
                    col += 1

                rs = raw["rowspan"]
                cs = raw["colspan"]

                if (
                    r + rs > len(rows)
                    or col + cs > MAX_COLUMNS
                ):
                    raise TableIssue(
                        "cell_span_out_of_bounds"
                    )

                if groups[r] != groups[r + rs - 1]:
                    raise TableIssue(
                        "rowspan_crosses_row_group"
                    )

                cell_id = (
                    f"{identity}:R{r + 1:03d}C{col + 1:03d}"
                )

                for y in range(r, r + rs):
                    for x in range(col, col + cs):
                        if (y, x) in occupied:
                            raise TableIssue(
                                "overlapping_cells"
                            )

                        occupied[y, x] = cell_id

                value = raw["source_html"]

                cells.append({
                    **raw,

                    "cell_id": cell_id,

                    "row_index": r,

                    "column_index": col,

                    "is_empty": not value.strip(),

                    "blocks": tokenize_content(
                        value,
                        cell_id,
                    ),
                })

                col += cs

        if not occupied:
            raise TableIssue("empty_table_grid")

        width = max(
            x for _, x in occupied
        ) + 1

        if len(rows) * width > MAX_SLOTS:
            raise TableIssue("table_size_limit")

        grid = [
            [
                occupied.get((r, c))
                for c in range(width)
            ]
            for r in range(len(rows))
        ]

        holes = any(
            v is None
            for row in grid
            for v in row
        )

        result.update(
            status="partial" if holes else "complete",

            issues=(
                ["unoccupied_grid_slots"]
                if holes
                else []
            ),

            row_count=len(rows),

            column_count=width,

            cells=cells,

            grid=grid,
        )

    except TableIssue as exc:
        result["issues"] = [str(exc)]

    return result


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _source_slice(pages, location):
    p, lo, hi = (
        location[k]
        for k in (
            "page",
            "start_offset",
            "end_offset",
        )
    )

    _require(
        1 <= p <= len(pages)
        and 0 <= lo < hi <= len(pages[p - 1]),

        "Invalid table source location",
    )

    return pages[p - 1][lo:hi]


def build_table_content_report(
    fields,
    unified,
    pages,
):
    tables = []

    for f in fields:
        for b in f["blocks"]:
            if b["type"] == "table":
                tables.append({
                    "owner_id": f["owner_id"],

                    "scope": f["scope"],

                    **analyse_table(b),
                })

    def locate(qid, location):
        source = _source_slice(
            pages,
            location,
        )

        matches = [
            t
            for t in tables
            if (
                t["scope"] == "question_content"

                and t["owner_id"].startswith(
                    qid + ":question_content:"
                )

                and t["source_text"] == source
            )
        ]

        _require(
            len(matches) == 1,

            "Ambiguous or missing table evidence",
        )

        table = matches[0]

        _require(
            table["status"] == "complete",

            "Verified table is incomplete",
        )

        _require(
            table["source_location"] in (
                None,
                location,
            ),

            "Conflicting table source locations",
        )

        table["source_location"] = dict(location)

        return table

    seen = set()

    for row in unified["decisions"]:
        qid = row["composite_id"]

        for s in row["statements"]:
            prov = s["provenance"]

            if prov["method"] != "observed_table":
                continue

            table = locate(
                qid,
                prov["table_source"],
            )

            _require(
                table["role"] in {
                    "unclassified",
                    "statement_table",
                },

                "Conflicting table roles",
            )

            source = prov["source_cell"]

            matches = [
                c
                for c in table["cells"]
                if all(
                    c[k] == source[k]
                    for k in (
                        "start_offset",
                        "end_offset",
                        "source_html",
                    )
                )
            ]

            _require(
                len(matches) == 1,

                "Statement cell evidence mismatch",
            )

            cell = matches[0]

            marker = re.fullmatch(
                r"\s*([a-h])\)\s*(\S[\s\S]*)",

                cell["source_html"],
            )

            _require(
                marker is not None

                and marker[1] == s["label"]

                and s["content"] == [{
                    "type": "text",

                    "value": marker[2].rstrip(),
                }]

                and s["correct_answer"] is None,

                "Statement content mismatch",
            )

            _require(
                s["statement_id"] not in seen

                and not any(
                    link["cell_id"] == cell["cell_id"]

                    for link in table["statement_links"]
                ),

                "Duplicate statement evidence",
            )

            seen.add(s["statement_id"])

            table["role"] = "statement_table"

            table["statement_links"].append({
                "statement_id": s["statement_id"],

                "cell_id": cell["cell_id"],

                "label": s["label"],
            })

        for evidence in row[
            "preserved_non_statement_tables"
        ]:
            table = locate(
                qid,
                evidence["source"],
            )

            _require(
                table["source_text"]
                == evidence["source_html"]

                and table["role"] in {
                    "unclassified",
                    "non_statement_table",
                },

                "Conflicting preserved table evidence",
            )

            table["role"] = "non_statement_table"

    cells = [
        c
        for t in tables
        for c in t["cells"]
    ]

    cell_fields = [
        {
            "owner_id": c["cell_id"],

            "scope": "table_cell",

            "blocks": c["blocks"],
        }

        for c in cells
    ]

    blocks = [
        b
        for c in cells
        for b in c["blocks"]
    ]

    _require(
        len({
            t["table_id"]
            for t in tables
        }) == len(tables)

        and len({
            c["cell_id"]
            for c in cells
        }) == len(cells)

        and len({
            b["block_id"]
            for b in blocks
        }) == len(blocks),

        "Duplicate table identity",
    )

    return {
        "schema_version": 1,

        "total_tables": len(tables),

        "statuses": dict(
            Counter(
                t["status"]
                for t in tables
            )
        ),

        "roles": dict(
            Counter(
                t["role"]
                for t in tables
            )
        ),

        "total_rows": sum(
            t["row_count"]
            for t in tables
        ),

        "total_cells": len(cells),

        "empty_cells": sum(
            c["is_empty"]
            for c in cells
        ),

        "total_cell_blocks": len(blocks),

        "linked_statements": len(seen),

        "cell_formula_report": build_formula_report(
            cell_fields
        ),

        "tables": tables,
    }