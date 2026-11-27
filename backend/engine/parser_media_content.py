"""Read-only media registry with exact source paths and unverified geometry."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from html.parser import HTMLParser

from .parser_content_blocks import tokenize_content
from .parser_table_content import analyse_table

PATH = re.compile(r"[A-Za-z0-9_./-]+")

BOX = re.compile(
    r"img_in_(image|chart|diagram)_box_"
    r"([0-9]{1,9})_([0-9]{1,9})_([0-9]{1,9})_([0-9]{1,9})"
    r"\.(?:jpg|jpeg|png|webp)", re.I,
)

MD = re.compile(r"!\[([^\]\n]*)\]\(([^()\n]+)\)")


class _Images(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.images.append(attrs)


def parse_media(source):
    issues = []
    attrs = []
    path = None
    kind = "html"

    m = MD.fullmatch(source)

    if m:
        kind = "markdown"
        attrs = [["alt", m[1]], ["src", m[2]]]
        path = m[2]

    else:
        reader = _Images()
        reader.feed(source)
        reader.close()

        if len(reader.images) != 1:
            issues.append("unresolved_image_markup")

        else:
            attrs = [list(a) for a in reader.images[0]]

            paths = [
                v
                for k, v in attrs
                if k == "src"
            ]

            if len(paths) == 1:
                path = paths[0]

            else:
                issues.append("missing_or_duplicate_src")

    if not (
        isinstance(path, str)
        and PATH.fullmatch(path)
        and all(
            p not in {"", ".", ".."}
            for p in path.split("/")
        )
    ):
        issues.append(
            "unsupported_or_unsafe_source_path"
        )

    return {
        "format": kind,
        "source_path": path,
        "attributes": attrs,
        "matchable": not issues,
        "issues": issues,
    }


def filename_geometry(path):
    m = BOX.fullmatch(
        path.rsplit("/", 1)[-1]
    )

    kind = m[1].lower() if m else "unknown"

    box = (
        [int(v) for v in m.groups()[1:]]
        if m
        else None
    )

    issues = []

    if box is None:
        issues.append(
            "filename_geometry_unavailable"
        )

    elif not (
        box[0] < box[2]
        and box[1] < box[3]
    ):
        issues.append("invalid_filename_bbox")
        box = None

    return kind, {
        "bbox": box,
        "method": "filename_coordinates" if m else None,
        "coordinate_space": "unverified",
        "verified": False,
    }, issues


def _asset_id(document, page, path):
    key = json.dumps(
        [document, page, path],
        ensure_ascii=False,
        separators=(",", ":"),
    )

    return "media_" + hashlib.sha256(
        key.encode("utf-8")
    ).hexdigest()


def _inventory(pages, layer):
    occurrences, gaps = [], []

    for page, source in enumerate(pages, 1):

        def add(block, base=0):
            lo = base + block["start_offset"]
            hi = base + block["end_offset"]

            if source[lo:hi] != block["source_text"]:
                raise ValueError(
                    "Media source span mismatch"
                )

            if block["type"] == "image":
                occurrences.append({
                    "layer": layer,
                    "page": page,
                    "start_offset": lo,
                    "end_offset": hi,
                    "source_text": block["source_text"],
                    **parse_media(
                        block["source_text"]
                    ),
                })

            elif (
                block["type"] == "unknown"
                or block["issues"]
            ):
                gaps.append({
                    "layer": layer,
                    "page": page,
                    "start_offset": lo,
                    "end_offset": hi,
                    "issues": block["issues"],
                })

        for b in tokenize_content(
            source,
            f"{layer}:P{page}",
        ):
            if b["type"] == "table":
                table = analyse_table(b)

                if table["status"] != "complete":
                    gaps.append({
                        "layer": layer,
                        "page": page,
                        "start_offset": b["start_offset"],
                        "end_offset": b["end_offset"],
                        "issues": table["issues"],
                    })

                for c in table["cells"]:
                    for child in c["blocks"]:
                        add(
                            child,
                            b["start_offset"]
                            + c["start_offset"],
                        )

            else:
                add(b)

    return occurrences, gaps


def build_media_report(
    document,
    raw_pages,
    normalized_pages,
    fields,
    tables,
):
    if len(raw_pages) != len(normalized_pages):
        raise ValueError("Page count mismatch")

    raw, gaps = _inventory(
        raw_pages,
        "raw",
    )

    normalized, more = _inventory(
        normalized_pages,
        "normalized",
    )

    gaps.extend(more)

    registry = {}

    by_path = defaultdict(list)

    for o in raw + normalized:

        if not o["matchable"]:
            continue

        path = o["source_path"]
        page = o["page"]

        key = (page, path)

        if key not in registry:

            kind, geometry, issues = (
                filename_geometry(path)
            )

            asset = {
                "asset_id": _asset_id(
                    document,
                    page,
                    path,
                ),

                "source_page": page,

                "source_path": path,

                "media_type_candidate": kind,

                "geometry_evidence": geometry,

                "issues": issues,

                "raw_occurrences": [],

                "normalized_occurrences": [],

                "reference_ids": [],
            }

            registry[key] = asset

            by_path[path].append(asset)

        registry[key][
            o["layer"] + "_occurrences"
        ].append(o)

    for asset in registry.values():

        r = len(asset["raw_occurrences"])

        n = len(asset["normalized_occurrences"])

        if r == n == 1:
            status = "source_matched"

        elif r > 1 or n > 1:
            status = "repeated_source_occurrence"

        elif not r:
            status = "normalized_only"

        else:
            status = "raw_only"

        asset["source_status"] = status

    refs, seen = [], set()

    def collect(
        owner,
        scope,
        blocks,
        table_id=None,
    ):
        for b in blocks:

            if b["type"] != "image":
                continue

            identity = b["block_id"]

            if identity in seen:
                raise ValueError(
                    "Duplicate media reference identity"
                )

            seen.add(identity)

            parsed = parse_media(
                b["source_text"]
            )

            candidates = (
                by_path.get(
                    parsed["source_path"],
                    [],
                )
                if parsed["matchable"]
                else []
            )

            asset = (
                candidates[0]
                if len(candidates) == 1
                else None
            )

            status = (
                asset["source_status"]
                if asset
                else "ambiguous_source_page"
                if candidates
                else "source_not_found"
                if parsed["matchable"]
                else "unresolved_reference"
            )

            refs.append({
                "reference_id": identity,

                "owner_id": owner,

                "scope": scope,

                "table_id": table_id,

                "source_text": b["source_text"],

                "start_offset": b["start_offset"],

                "end_offset": b["end_offset"],

                **parsed,

                "asset_id": (
                    asset["asset_id"]
                    if asset
                    else None
                ),

                "candidate_asset_ids": [
                    a["asset_id"]
                    for a in candidates
                ],

                "source_status": status,

                "requires_review": (
                    status != "source_matched"
                    or bool(
                        asset and asset["issues"]
                    )
                ),

                "ownership_verified": False,
            })

            if asset:
                asset["reference_ids"].append(
                    identity
                )

    for f in fields:
        collect(
            f["owner_id"],
            f["scope"],
            f["blocks"],
        )

    for t in tables:

        if t["status"] != "complete":
            gaps.append({
                "layer": "content_table",
                "table_id": t["table_id"],
                "issues": t["issues"],
            })

        for c in t["cells"]:
            collect(
                c["cell_id"],
                "table_cell",
                c["blocks"],
                t["table_id"],
            )

    assets = list(registry.values())

    for a in assets:
        a["reference_count"] = len(
            a["reference_ids"]
        )

    return {
        "schema_version": 1,

        "raw_occurrences": len(raw),

        "normalized_occurrences": len(normalized),

        "unmatchable_source_occurrences": [
            o
            for o in raw + normalized
            if not o["matchable"]
        ],

        "total_assets": len(assets),

        "total_references": len(refs),

        "distinct_source_paths": len(by_path),

        "asset_types": dict(
            Counter(
                a["media_type_candidate"]
                for a in assets
            )
        ),

        "asset_statuses": dict(
            Counter(
                a["source_status"]
                for a in assets
            )
        ),

        "reference_statuses": dict(
            Counter(
                r["source_status"]
                for r in refs
            )
        ),

        "reference_scopes": dict(
            Counter(
                r["scope"]
                for r in refs
            )
        ),

        "bbox_candidates": sum(
            a["geometry_evidence"]["bbox"]
            is not None
            for a in assets
        ),

        "unreferenced_raw_assets": sum(
            bool(a["raw_occurrences"])
            and not a["reference_ids"]
            for a in assets
        ),

        "shared_assets": sum(
            a["reference_count"] > 1
            for a in assets
        ),

        "inventory_gaps": gaps,

        "assets": assets,

        "references": refs,
    }