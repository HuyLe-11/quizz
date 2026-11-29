"""Read-only native media projection. No OCR calls or external downloads."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from copy import deepcopy

import pymupdf

from .parser_content_blocks import tokenize_content
from .parser_media_content import parse_media, filename_geometry
from .parser_native_evidence import build_native_evidence
from .parser_question_scope import build_question_scope_report
from .parser_production_model import KEY as PRESENTATION_KEY, _fingerprint
from .parser_field_alignment import GROUP


KEY = "inline_media_v1"

LABEL = re.compile(r"^\s*([A-D])[.)]\s*$")

FIGURE = re.compile(
    r"\b(?:hình|sơ đồ|biểu đồ|figure|diagram|graph|chart)\b",
    re.I,
)


def _images(text):
    for b in tokenize_content(text, "media"):
        if b["type"] == "image":
            m = parse_media(b["source_text"])

            if m["matchable"]:
                kind, geometry, _ = filename_geometry(
                    m["source_path"]
                )

                if geometry["bbox"]:
                    yield (
                        m["source_path"],
                        kind,
                        geometry["bbox"],
                        b["source_text"],
                    )


def _iou(a, b):
    union = (
        a.get_area()
        + b.get_area()
        - (a & b).get_area()
    )

    return (a & b).get_area() / union if union > 0 else 0


def _rect(box, scale):
    return pymupdf.Rect([v / scale for v in box])


def _calibrate(pages, occurrences, graphics):
    if not pages or any(
        p.rotation
        or p.cropbox_position != pymupdf.Point(0, 0)
        or p.rect != pages[0].rect
        for p in pages
    ):
        return None

    estimates = []

    for k in range(50, 601):
        scale = k / 100
        hits = []

        for path, (pn, _, box, _) in occurrences.items():
            a = _rect(box, scale)

            if not pages[pn - 1].rect.contains(a):
                continue

            pairs = [
                (i, _iou(a, g))
                for i, g in enumerate(graphics[pn])
            ]

            good = [
                (i, s)
                for i, s in pairs
                if s >= 0.70
            ]

            if len(good) == 1:
                hits.append(
                    (path, pn, good[0][0], good[0][1])
                )

        if (
            len(hits) >= 2
            and len({
                (p, i)
                for _, p, i, _ in hits
            }) == len(hits)
        ):
            estimates.append((
                len(hits),
                sum(s for _, _, _, s in hits),
                scale,
            ))

    if not estimates:
        return None

    best = max(estimates)

    competitors = [
        s for n, _, s in estimates
        if n == best[0]
    ]

    if max(competitors) - min(competitors) > 0.16:
        return None

    return best[2]


def build_scan_inline_media(
    pdf_bytes,
    raw_pages,
    questions,
    exam_id,
    ocr_pages,
):
    """Project only a uniquely owned, bounded scan illustration."""

    from .pdf_layout import QUESTION_RE, _sources, bbox

    if len(raw_pages) != len(ocr_pages):
        return {}, {}

    occurrences = defaultdict(list)
    claims = defaultdict(list)

    for pn, text in enumerate(raw_pages, 1):
        for path, kind, box, _ in _images(text):
            occurrences[path].append(
                (pn, kind, box)
            )

    if not occurrences or len(occurrences) > 120:
        return {}, {}

    for q in questions:
        for b in q["question_content"]:
            for path, _, _, _ in _images(b["value"]):
                claims[path].append(
                    (q, "stem")
                )

        for opt in q["mcp_options"]:
            for b in opt["content"]:
                for path, _, _, _ in _images(b["value"]):
                    claims[path].append(
                        (q, "option")
                    )

    entries, crops = {}, {}

    total_bytes = 0

    with pymupdf.open(
        stream=pdf_bytes,
        filetype="pdf",
    ) as doc:

        if len(doc) != len(raw_pages):
            return {}, {}

        for pn, (page, raw) in enumerate(
            zip(doc, ocr_pages),
            1,
        ):
            if (
                page.rotation
                or page.rect != page.mediabox
                or page.cropbox != page.mediabox
                or page.get_text("text").strip()
                or page.first_widget is not None
                or not isinstance(raw, dict)
            ):
                continue

            images = page.get_image_info()

            if len(images) != 1 or (
                (
                    pymupdf.Rect(images[0]["bbox"])
                    & page.rect
                ).get_area()
                < 0.95 * page.rect.get_area()
            ):
                continue

            sources = [
                (n, d)
                for n, d in _sources(raw)
                if d
                and isinstance(
                    n.get("parsing_res_list"),
                    list,
                )
            ]

            if len(sources) != 1:
                continue

            node, (w, h) = sources[0]

            if abs(
                (w / h)
                / (page.rect.width / page.rect.height)
                - 1
            ) > 0.01:
                continue

            blocks = []

            for b in node["parsing_res_list"]:
                if not isinstance(b, dict):
                    break

                box = bbox(b.get("block_bbox"))

                if not box or not (
                    0 <= box[0] < box[2] <= w
                    and 0 <= box[1] < box[3] <= h
                ):
                    break

                label = str(
                    b.get("block_label", "")
                ).lower()

                text = b.get("block_content") or ""

                if not isinstance(text, str):
                    break

                blocks.append(
                    (label, text, box)
                )

            else:
                # Never estimate individual question positions
                # inside a combined OCR layout block.

                heads = []

                for label, text, box in blocks:
                    matches = [
                        QUESTION_RE.match(line)
                        for line in text.splitlines()
                    ]

                    numbers = [
                        int(m[1])
                        for m in matches
                        if m
                    ]

                    if numbers:
                        if (
                            len(numbers) != 1
                            or not QUESTION_RE.match(text)
                        ):
                            break

                        heads.append(
                            (numbers[0], box)
                        )

                else:
                    heads.sort(
                        key=lambda pair: pair[1][1]
                    )

                    if len({
                        n for n, _ in heads
                    }) != len(heads):
                        continue

                    for path, found in occurrences.items():
                        if (
                            len(found) != 1
                            or found[0][0] != pn
                        ):
                            continue

                        _, kind, source_box = found[0]

                        owners = claims[path]

                        if (
                            len(owners) != 1
                            or owners[0][1] != "stem"
                        ):
                            continue

                        q = owners[0][0]

                        stem = "\n".join(
                            b["value"]
                            for b in q["question_content"]
                        )

                        if (
                            q.get("page_number") != pn
                            or q.get("shared_passage")
                            or q.get(
                                PRESENTATION_KEY,
                                {},
                            ).get("response_mode") == "true_false"
                            or not FIGURE.search(stem)
                        ):
                            continue

                        number = q.get(
                            "source_question_number",
                            q.get("question_id"),
                        )

                        bands = [
                            (a, b)
                            for (n, a), (m, b)
                            in zip(heads, heads[1:])
                            if n == number
                            and m == n + 1
                            and a[3] <= b[1]
                        ]

                        if len(bands) != 1:
                            continue

                        a, b = bands[0]

                        box = tuple(source_box)

                        if not (
                            a[1]
                            <= box[1]
                            < box[3]
                            <= b[1]
                        ):
                            continue

                        labels = {
                            "image": {"image", "figure"},
                            "chart": {"chart"},
                            "diagram": {"diagram"},
                        }

                        matched = [
                            (label, text, r)
                            for label, text, r in blocks
                            if r == box
                            and label in labels.get(
                                kind,
                                set(),
                            )
                        ]

                        if len(matched) != 1:
                            continue

                        # Reject overlap with other layout blocks.

                        pixel = pymupdf.Rect(box)

                        if any(
                            (
                                pixel & pymupdf.Rect(r)
                            ).get_area() > 0
                            for item in blocks
                            for r in [item[2]]
                            if item != matched[0]
                        ):
                            continue

                        clip = pymupdf.Rect(
                            box[0] * page.rect.width / w,
                            box[1] * page.rect.height / h,
                            box[2] * page.rect.width / w,
                            box[3] * page.rect.height / h,
                        )

                        if (
                            clip.get_area()
                            > 0.5 * page.rect.get_area()
                            or clip.width * clip.height
                            * 6.25 > 4_000_000
                            or len(crops) >= 80
                        ):
                            continue

                        # Ignore removable red answer circles.
                        # Reject annotations that may carry content.

                        unsafe = False

                        for annot in page.annots() or ():
                            if (
                                annot.rect & clip
                            ).get_area() <= 0:
                                continue

                            color = (
                                annot.colors.get("stroke")
                                or []
                            )

                            if (
                                annot.type[1] != "Circle"
                                or len(color) != 3
                                or color[0] < 0.8
                                or max(color[1:]) > 0.2
                                or annot.colors.get("fill")
                            ):
                                unsafe = True
                                break

                        if unsafe:
                            continue

                        pix = page.get_pixmap(
                            matrix=pymupdf.Matrix(
                                2.5,
                                2.5,
                            ),
                            clip=clip,
                            alpha=False,
                            annots=False,
                        )

                        data = pix.tobytes("png")

                        if (
                            len(data) > 2 * 1024 * 1024
                            or total_bytes + len(data)
                            > 16 * 1024 * 1024
                        ):
                            continue

                        digest = hashlib.sha256(
                            f"scan:{pn}:{path}".encode()
                        ).hexdigest()[:32]

                        name = (
                            f"{exam_id}/"
                            f"question-media-{digest}.png"
                        )

                        entry = entries.setdefault(
                            q["id"],
                            {
                                "fingerprint": _fingerprint(q),
                                "assets": {},
                                "question": stem,
                                "override_stem": False,
                            },
                        )

                        entry["assets"][path] = {
                            "image_path": name,
                            "page": pn,
                            "bbox": list(clip),
                            "method": "scan_layout_candidate",
                        }

                        crops[name] = data

                        total_bytes += len(data)

    return entries, crops


def build_inline_media(pdf_bytes, raw_pages, questions, exam_id):
    """Return question-ID sidecars plus bounded local crop bytes."""

    occurrences = defaultdict(list)

    for pn, text in enumerate(raw_pages, 1):
        for path, kind, box, markup in _images(text):
            occurrences[path].append(
                (pn, kind, box, markup)
            )

    unique = {
        k: v[0]
        for k, v in occurrences.items()
        if len(v) == 1
    }

    if not unique or len(unique) > 120:
        return {}, {}

    qs = deepcopy(questions)

    for q in qs:
        for role in ("section_instruction", "shared_passage"):
            if (
                q.get(role)
                and q["question_content"]
                and q["question_content"][0]["value"].strip()
                == q[role].strip()
            ):
                q["question_content"].pop(0)

    native = build_native_evidence(pdf_bytes)
    scope = build_question_scope_report(qs, native)

    decisions = {
        d["composite_id"]: d
        for d in scope["decisions"]
    }

    by_id = {
        q["composite_id"]: q
        for q in questions
    }

    by_page = {
        p["page"]: p
        for p in native["pages"]
    }

    claims = defaultdict(list)

    for q in questions:
        for b in q["question_content"]:
            for path, _, _, markup in _images(b["value"]):
                claims[path].append(
                    (q["composite_id"], "stem", markup)
                )

        for o in q["mcp_options"]:
            for b in o["content"]:
                for path, _, _, markup in _images(b["value"]):
                    claims[path].append(
                        (q["composite_id"], "option", markup)
                    )

    entries, crops = {}, {}

    with pymupdf.open(
        stream=pdf_bytes,
        filetype="pdf",
    ) as doc:

        pages = list(doc)

        if len(pages) != len(raw_pages):
            return {}, {}

        graphics = {
            p.number + 1: list(p.cluster_drawings()) + [
                pymupdf.Rect(i["bbox"])
                for i in p.get_image_info()
                if min(i["width"], i["height"]) >= 10
            ]
            for p in pages
        }

        scale = _calibrate(pages, unique, graphics)

        if scale is None:
            return {}, {}

        def entry(qid):
            q = by_id[qid]

            return entries.setdefault(
                q["id"],
                {
                    "fingerprint": _fingerprint(q),
                    "assets": {},
                    "question": "\n".join(
                        b["value"]
                        for b in q["question_content"]
                    ),
                    "override_stem": False,
                    "scale_candidate": scale,
                },
            )

        def save(qid, path, pn, box, method):
            p = pages[pn - 1]
            box = box & p.rect

            if (
                box.is_empty
                or box.get_area() > 0.5 * p.rect.get_area()
                or box.width * box.height * 6.25 > 4_000_000
            ):
                return False

            digest = hashlib.sha256(
                (str(pn) + path).encode()
            ).hexdigest()[:32]

            name = f"{exam_id}/question-media-{digest}.png"

            if name not in crops:
                pix = p.get_pixmap(
                    matrix=pymupdf.Matrix(2.5, 2.5),
                    clip=box,
                    alpha=False,
                )

                data = pix.tobytes("png")

                if (
                    len(data) > 2 * 1024 * 1024
                    or len(crops) >= 80
                ):
                    return False

                crops[name] = data

            entry(qid)["assets"][path] = {
                "image_path": name,
                "page": pn,
                "bbox": list(box),
                "method": method,
            }

            return True

        def corroborated(pn, rect):
            matches = [
                g for g in graphics[pn]
                if _iou(rect, g) >= 0.70
            ]

            if len(matches) == 1:
                return rect | matches[0]

            expanded = rect + (-5, -5, 5, 5)

            components = [
                g for g in graphics[pn]
                if expanded.contains(g)
                and g.get_area() > 0
            ]

            if not components:
                return None

            words = [
                pymupdf.Rect(w[:4])
                for w in pages[pn - 1].get_text("words")
                if expanded.contains(pymupdf.Rect(w[:4]))
            ]

            union = pymupdf.Rect()

            for g in components + words:
                union |= g

            return (
                rect | union
                if _iou(rect, union) >= 0.80
                else None
            )

        groups = []

        for i, a in enumerate(scope["events"][:-1]):
            b = scope["events"][i + 1]

            if (
                a["kind"] != "shared_context"
                or b["kind"] != "question"
                or a["page"] != b["page"]
            ):
                continue

            m = GROUP.search(a["text"])

            if not m:
                continue

            lo, hi = map(int, m.groups())

            if (
                not 1 <= hi - lo <= 8
                or b["number"] != lo
                or (
                    "và" in m[0].lower()
                    and hi != lo + 1
                )
            ):
                continue

            members = [
                q for q in questions
                if q["section_index"] == a["section_index"]
                and lo <= q["source_question_number"] <= hi
            ]

            values = {
                q.get("shared_passage")
                for q in members
            }

            if (
                len(members) == hi - lo + 1
                and len({
                    q["source_question_number"]
                    for q in members
                }) == len(members)
                and len(values) == 1
                and next(iter(values))
                and all(
                    decisions[q["composite_id"]]["status"]
                    == "bounded_candidate"
                    and q.get(
                        PRESENTATION_KEY, {}
                    ).get("response_mode") != "true_false"
                    for q in members
                )
            ):
                groups.append(
                    (a, b, members, next(iter(values)))
                )

        candidates = defaultdict(list)

        for path, (pn, kind, box, markup) in unique.items():
            rect = _rect(box, scale)

            if not pages[pn - 1].rect.contains(rect):
                continue

            hits = [
                qid for qid, d in decisions.items()
                if d["status"] == "bounded_candidate"
                and any(
                    r["page"] == pn
                    and r["y_range"][0] <= rect.y0
                    and rect.y1 <= r["y_range"][1]
                    for r in d["regions"]
                )
            ]

            if not hits:
                group_hits = [
                    (members, shared)
                    for a, b, members, shared in groups
                    if a["page"] == pn
                    and a["bbox"][3] <= rect.y0
                    and rect.y1 <= b["bbox"][1]
                ]

                if len(group_hits) != 1:
                    continue

                members, shared = group_hits[0]

                member_ids = {
                    q["composite_id"]
                    for q in members
                }

                box = corroborated(pn, rect)

                if box is None:
                    continue

                existing = {
                    p for p, _, _, _ in _images(shared)
                }

                owners = claims[path]

                if (
                    path in existing
                    and {
                        (qid, role)
                        for qid, role, _ in owners
                    } == {
                        (qid, "stem")
                        for qid in member_ids
                    }
                    and len(owners) == len(member_ids)
                ):
                    for qid in member_ids:
                        save(
                            qid, path, pn, box,
                            "shared_context_candidate",
                        )

                    continue

                if (
                    len(owners) != 1
                    or owners[0][0] not in member_ids
                    or owners[0][1] != "option"
                ):
                    continue

                owner, _, source = owners[0]
                q = by_id[owner]

                options = [
                    {
                        "label": o["label"],
                        "content": "\n".join(
                            b["value"]
                            for b in o["content"]
                        ),
                    }
                    for o in q["mcp_options"]
                ]

                if (
                    sum(
                        o["content"].count(source)
                        for o in options
                    ) != 1
                    or any(
                        entry(k)["question"].count(shared) != 1
                        for k in member_ids
                    )
                ):
                    continue

                if not all(
                    save(
                        k, path, pn, box,
                        "shared_context_candidate",
                    )
                    for k in sorted(member_ids)
                ):
                    continue

                for k in member_ids:
                    e = entry(k)

                    e["question"] = e["question"].replace(
                        shared,
                        shared + "\n" + source,
                        1,
                    )

                    e["override_stem"] = True

                for o in options:
                    o["content"] = o["content"].replace(
                        source, "", 1
                    ).strip()

                entry(owner)["option_overrides"] = options

                continue

            if len(hits) != 1:
                continue

            target = hits[0]

            if len(claims[path]) != 1:
                continue

            owner, role, source = claims[path][0]

            geom = [
                g for g in graphics[pn]
                if _iou(rect, g) >= 0.70
            ]

            if owner == target and role == "stem":
                checked = corroborated(pn, rect)

                if checked is not None:
                    for l in by_page[pn]["lines"]:
                        lb = pymupdf.Rect(l["bbox"])
                        text = l["text"].strip()

                        if (
                            text in "ABCD"
                            and len(text) == 1
                            and rect.y1 - 3 <= lb.y0 < checked.y1
                            and checked.x0 <= lb.x0 < checked.x1
                        ):
                            checked.y1 = max(
                                rect.y1, lb.y0
                            )

                if checked is not None and save(
                    target, path, pn, checked,
                    "native_graphic_candidate",
                ):
                    continue

            if owner != target:
                q = by_id[target]

                text = "\n".join(
                    b["value"]
                    for b in q["question_content"]
                )

                old = entry(owner)

                if (
                    kind == "chart"
                    and role == "stem"
                    and len(geom) == 1
                    and q["page_number"]
                    == pn
                    == by_id[owner]["page_number"]
                    and all(
                        by_id[k].get(
                            PRESENTATION_KEY, {}
                        ).get("response_mode") != "true_false"
                        for k in (owner, target)
                    )
                    and FIGURE.search(text)
                    and not list(_images(text))
                    and old["question"].count(source) == 1
                    and save(
                        target, path, pn, rect | geom[0],
                        "chart_scope_candidate",
                    )
                ):
                    old["question"] = old["question"].replace(
                        source, "", 1
                    ).strip()

                    old["override_stem"] = True

                    entry(target)["question"] += "\n" + source
                    entry(target)["override_stem"] = True

                continue

            if role == "stem":
                candidates[target].append(
                    (path, pn, rect, markup)
                )

        # Preserve the existing text-based visual choice projection.
        for qid, items in candidates.items():
            q = by_id[qid]

            if (
                q["mcp_options"]
                or q.get("match_pairs")
                or q.get("fill_in_answers")
                or q.get(
                    PRESENTATION_KEY, {}
                ).get("semantic_type") != "single_choice"
                or q.get(
                    PRESENTATION_KEY, {}
                ).get("response_mode") != "review"
                or len(items) != 4
                or len({
                    p for _, p, _, _ in items
                }) != 1
            ):
                continue

            pn = items[0][1]

            local = {
                i
                for r in decisions[qid]["regions"]
                if r["page"] == pn
                for i in r["candidate_line_ids"]
            }

            labels = [
                (
                    LABEL.fullmatch(l["text"])[1],
                    pymupdf.Rect(l["bbox"]),
                )
                for l in by_page[pn]["lines"]
                if l["line_id"] in local
                and LABEL.fullmatch(l["text"])
            ]

            if sorted(k for k, _ in labels) != list("ABCD"):
                continue

            assigned = {}

            for path, _, rect, markup in items:
                words = [
                    pymupdf.Rect(w[:4])
                    for w in pages[pn - 1].get_text("words")
                    if (
                        rect + (-3, -3, 3, 3)
                    ).contains(pymupdf.Rect(w[:4]))
                ]

                union = pymupdf.Rect()

                for w in words:
                    union |= w

                if (
                    len(words) < 2
                    or _iou(rect, union) < 0.80
                ):
                    continue

                hits = [
                    k for k, r in labels
                    if -3 <= rect.x0 - r.x1 <= 24
                    and rect.y0 - 5
                    <= (r.y0 + r.y1) / 2
                    <= rect.y1 + 5
                ]

                if (
                    len(hits) == 1
                    and hits[0] not in assigned
                ):
                    assigned[hits[0]] = (
                        path, rect | union, markup
                    )

            if (
                sorted(assigned) != list("ABCD")
                or any(
                    (a[2] & b[2]).get_area() > 0
                    for i, a in enumerate(items)
                    for b in items[i + 1:]
                )
            ):
                continue

            e = entry(qid)

            if any(
                e["question"].count(v[2]) != 1
                for v in assigned.values()
            ):
                continue

            if {
                p for p, _, _, _ in _images(e["question"])
            } != {
                v[0] for v in assigned.values()
            }:
                continue

            before_assets = set(e["assets"])
            before_crops = set(crops)

            if not all(
                save(
                    qid, path, pn, rect,
                    "native_label_candidate",
                )
                for path, rect, _ in assigned.values()
            ):
                for path in set(e["assets"]) - before_assets:
                    del e["assets"][path]

                for name in set(crops) - before_crops:
                    del crops[name]

                continue

            e["options"] = [
                {
                    "label": k,
                    "content": assigned[k][2],
                }
                for k in "ABCD"
            ]

            e["override_stem"] = True

            for _, _, markup in assigned.values():
                e["question"] = e["question"].replace(
                    markup, "", 1
                )

            e["question"] = e["question"].strip()

        # Reconcile OCR reading order with native question bands.

        def native_lines(qid, pn):
            ids = {
                i
                for r in decisions[qid]["regions"]
                if r["page"] == pn
                for i in r["candidate_line_ids"]
            }

            return [
                l for l in by_page[pn]["lines"]
                if l["line_id"] in ids
            ]

        def bounded(qid, pn, box):
            return (
                decisions[qid]["status"] == "bounded_candidate"
                and any(
                    r["page"] == pn
                    and r["y_range"][0] <= box.y0
                    and box.y1 <= r["y_range"][1]
                    for r in decisions[qid]["regions"]
                )
            )

        def option_text(q):
            return [
                {
                    "label": o["label"],
                    "content": "\n".join(
                        b["value"]
                        for b in o["content"]
                    ),
                }
                for o in q["mcp_options"]
            ]

        def compact(text):
            return "".join(text.split()).casefold()

        def separated(q):
            blocks = [
                b["value"]
                for b in q["question_content"]
            ]

            count = 0

            for role in (
                "section_instruction",
                "shared_passage",
            ):
                if (
                    q.get(role)
                    and count < len(blocks)
                    and blocks[count].strip()
                    == q[role].strip()
                ):
                    count += 1

            if count:
                parts = [
                    v.strip()
                    for v in blocks[:count]
                ]

                if blocks[count:]:
                    parts.append(
                        "\n".join(blocks[count:]).strip()
                    )

                return "\n\n".join(parts)

            return "\n".join(blocks)

        # Separate explicit context blocks, not inferred sentences.
        for qid, q in by_id.items():
            passage = q.get("shared_passage")

            if (
                not passage
                or q.get(
                    PRESENTATION_KEY, {}
                ).get("response_mode") == "true_false"
            ):
                continue

            e = entry(qid)

            old = "\n".join(
                b["value"]
                for b in q["question_content"]
            )

            if (
                e["question"] == old
                and separated(q) != old
            ):
                e["question"] = separated(q)
                e["override_stem"] = True

        for qid, q in by_id.items():
            pn = q["page_number"]

            if (
                pn not in by_page
                or decisions[qid]["status"] != "bounded_candidate"
            ):
                continue

            presentation = q.get(PRESENTATION_KEY, {})

            if presentation.get("response_mode") == "true_false":
                continue

            e = entry(qid)
            lines = native_lines(qid, pn)

            labels = [
                (m[1], pymupdf.Rect(l["bbox"]))
                for l in lines
                if (m := LABEL.fullmatch(l["text"]))
            ]

            # Image-only choices with separate legend.
            if (
                not q["mcp_options"]
                and not q.get("match_pairs")
                and not q.get("fill_in_answers")
                and presentation.get("semantic_type")
                == "single_choice"
                and presentation.get("response_mode")
                == "review"
                and "options" not in e
                and sorted(k for k, _ in labels)
                == list("ABCD")
            ):
                assigned = {}
                ambiguous = False

                for path, (p, _, box, markup) in unique.items():
                    if (
                        p != pn
                        or claims[path] != [
                            (qid, "stem", markup)
                        ]
                    ):
                        continue

                    rect = _rect(box, scale)
                    checked = corroborated(pn, rect)

                    if (
                        checked is None
                        or not bounded(qid, pn, checked)
                    ):
                        continue

                    hits = [
                        k for k, r in labels
                        if -3 <= rect.x0 - r.x1 <= 24
                        and rect.y0 - 5
                        <= (r.y0 + r.y1) / 2
                        <= rect.y1 + 5
                    ]

                    if (
                        len(hits) > 1
                        or (
                            hits
                            and hits[0] in assigned
                        )
                    ):
                        ambiguous = True
                        break

                    if hits:
                        assigned[hits[0]] = (
                            path, checked, markup
                        )

                if (
                    not ambiguous
                    and sorted(assigned) == list("ABCD")
                ):
                    text = e["question"]

                    pattern = (
                        r"<div\b[^>]*>\s*"
                        r"([A-D])[.)]\s*</div>"
                    )

                    if (
                        sorted(
                            re.findall(pattern, text, flags=re.I)
                        ) == list("ABCD")
                        and all(
                            text.count(v[2]) == 1
                            for v in assigned.values()
                        )
                        and all(
                            (a[1] & b[1]).get_area() == 0
                            for i, a in enumerate(
                                assigned.values()
                            )
                            for b in list(
                                assigned.values()
                            )[i + 1:]
                        )
                        and all(
                            save(
                                qid, path, pn, box,
                                "native_visual_choice",
                            )
                            for path, box, _ in assigned.values()
                        )
                    ):
                        for _, _, markup in assigned.values():
                            text = text.replace(markup, "", 1)

                        e["question"] = re.sub(
                            r"\n{3,}",
                            "\n\n",
                            re.sub(
                                pattern, "", text,
                                flags=re.I,
                            ),
                        ).strip()

                        e["override_stem"] = True

                        e["options"] = [
                            {
                                "label": k,
                                "content": assigned[k][2],
                            }
                            for k in "ABCD"
                        ]

            # Move trailing media out of the last answer only
            # when all four source answers match independently.
            if (
                q["type"] != "mcp"
                or presentation.get("response_mode") == "review"
                or e.get("option_overrides")
                or [
                    o["label"]
                    for o in q["mcp_options"]
                ] != list("ABCD")
            ):
                continue

            opts = option_text(q)
            original = opts[-1]["content"]
            images = list(_images(original))

            if (
                not images
                or any(
                    list(_images(o["content"]))
                    for o in opts[:-1]
                )
            ):
                continue

            first = original.find(images[0][3])
            suffix = original[first:]
            stripped = suffix

            for _, _, _, markup in images:
                stripped = stripped.replace(markup, "", 1)

            if re.sub(
                r"<div\b[^>]*>[^<>]*</div>",
                "",
                stripped,
                flags=re.I,
            ).strip():
                continue

            opts[-1]["content"] = original[:first].strip()

            native_choices = [
                (
                    m[1],
                    m[2].strip(),
                    pymupdf.Rect(l["bbox"]),
                )
                for l in lines
                if (
                    m := re.fullmatch(
                        r"\s*([A-D])[.)]\s+(.+)",
                        l["text"].strip(),
                    )
                )
            ]

            if (
                sorted(
                    k for k, _, _ in native_choices
                ) != list("ABCD")
                or any(
                    compact(o["content"]) != compact(
                        next(
                            t for k, t, _ in native_choices
                            if k == o["label"]
                        )
                    )
                    for o in opts
                )
            ):
                continue

            boxes = []

            for path, _, box, markup in images:
                if (
                    path not in unique
                    or unique[path][0] != pn
                    or claims[path] != [
                        (qid, "option", markup)
                    ]
                ):
                    break

                rect = _rect(box, scale)
                checked = corroborated(pn, rect)

                if checked is None:
                    nearby = [
                        g for g in graphics[pn]
                        if g.get_area() > 0
                        and (
                            (rect & g).get_area()
                            / g.get_area()
                        ) >= 0.90
                    ]

                    union = pymupdf.Rect()

                    for g in nearby:
                        union |= g

                    if (
                        not nearby
                        or _iou(rect, union) < 0.80
                    ):
                        break

                    checked = rect | union

                if (
                    checked.y0 >= min(
                        r.y0
                        for _, _, r in native_choices
                    ) - 5
                    or any(
                        (checked & r).get_area() > 0
                        for _, _, r in native_choices
                    )
                ):
                    break

                boxes.append((path, checked))

            if len(boxes) != len(images):
                continue

            targets = [qid]
            passage = q.get("shared_passage")

            if passage and FIGURE.search(passage):
                from .parser_context_heading import (
                    expand_context_heading,
                )

                from .parser_shared_context import (
                    question_range,
                )

                matches = []

                for l in by_page[pn]["lines"]:
                    heading = expand_context_heading(
                        l["text"],
                        lambda t: bool(question_range(t)),
                    )

                    span = question_range(heading[0])

                    if (
                        not span
                        or span[0] != q["source_question_number"]
                    ):
                        continue

                    members = [
                        v for v in questions
                        if v["section_index"] == q["section_index"]
                        and span[0]
                        <= v["source_question_number"]
                        <= span[1]
                    ]

                    if (
                        [
                            v["source_question_number"]
                            for v in members
                        ] != list(
                            range(span[0], span[1] + 1)
                        )
                        or any(
                            v["page_number"] != pn
                            or v.get("shared_passage") != passage
                            or decisions[
                                v["composite_id"]
                            ]["status"] != "bounded_candidate"
                            for v in members
                        )
                    ):
                        continue

                    lo = l["bbox"][1]

                    hi = decisions[
                        members[-1]["composite_id"]
                    ]["regions"][-1]["y_range"][1]

                    if all(
                        lo <= b.y0 and b.y1 <= hi
                        for _, b in boxes
                    ):
                        matches.append((
                            [
                                v["composite_id"]
                                for v in members
                            ],
                            l,
                            heading,
                        ))

                if len(matches) != 1:
                    continue

                targets, group_line, heading = matches[0]

                if any(
                    entry(k)["question"].count(passage) != 1
                    for k in targets
                ):
                    continue

            elif (
                not FIGURE.search(e["question"])
                or not all(
                    bounded(qid, pn, b)
                    for _, b in boxes
                )
            ):
                continue

            # Restore an exact source passage differing by
            # one spurious standalone number.
            restored = passage

            if (
                passage
                and len(targets) > 1
                and len(heading) == 2
            ):
                start_y = group_line["bbox"][1]

                stop_y = decisions[
                    qid
                ]["regions"][0]["y_range"][0]

                continuation = [
                    l["text"].strip()
                    for l in sorted(
                        by_page[pn]["lines"],
                        key=lambda l: (
                            l["bbox"][1],
                            l["bbox"][0],
                        ),
                    )
                    if start_y + 1 < l["bbox"][1] < stop_y
                    and not any(
                        (
                            pymupdf.Rect(l["bbox"]) & b
                        ).get_area() > 0
                        for _, b in boxes
                    )
                ]

                source_passage = " ".join([
                    heading[1].strip(),
                    *continuation,
                ])

                words = passage.split()

                number_candidates = [
                    i
                    for i, w in enumerate(words)
                    if w.isdecimal()
                    and compact(
                        " ".join(words[:i] + words[i + 1:])
                    ) == compact(source_passage)
                ]

                if len(number_candidates) == 1:
                    restored = source_passage

            if not all(
                save(
                    k, path, pn, b,
                    "native_stem_visual",
                )
                for k in targets
                for path, b in boxes
            ):
                continue

            for k in targets:
                target = entry(k)

                if passage and len(targets) > 1:
                    target["question"] = (
                        target["question"].replace(
                            passage,
                            restored + "\n" + suffix,
                            1,
                        )
                    )

                else:
                    target["question"] += "\n\n" + suffix

                target["override_stem"] = True

            e["option_overrides"] = opts

        return {
            k: v
            for k, v in entries.items()
            if v["assets"] or v["override_stem"]
        }, crops


def project_media(item, question, exam):
    """Overlay presentation fields without mutating stored questions."""

    entry = (
        (exam.get("extra") or {})
        .get(KEY, {})
        .get(question["id"])
    )

    if (
        not entry
        or entry["fingerprint"] != _fingerprint(question)
    ):
        return {}

    if (
        entry["override_stem"]
        and item.get("response_mode") != "true_false"
    ):
        item["question"] = entry["question"]

    if (
        "option_overrides" in entry
        and item.get("response_mode")
        not in {"review", "true_false"}
    ):
        item["options"] = deepcopy(
            entry["option_overrides"]
        )

    if (
        "options" in entry
        and item.get("response_mode") == "review"
    ):
        item.update(
            type="mcp",
            response_mode="image_choice",
            multiple_choice=False,
            options=deepcopy(entry["options"]),
            option_answer=[],
            user_confirmed_answer=None,
            fill_in_answers=[],
            requires_review=True,
        )

    return {
        key: asset["image_path"]
        for key, asset in entry["assets"].items()
    }