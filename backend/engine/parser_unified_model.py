"""Build a versioned presentation model without mutating legacy questions."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from .parser_field_alignment import expected_fields, require, sha


def _index(rows, key):
    result = {r[key]: r for r in rows}
    require(len(result) == len(rows), 'Duplicate ' + key)
    return result


def _value(blocks):
    return '\n'.join(b['value'] for b in blocks)


def _true_false_stem(q, decision, tables):
    """Remove only exactly accounted duplicate statement content."""
    stem = deepcopy(q['question_content'])
    statements = decision['statements']
    labels = decision['expected_labels']

    if (decision['statement_status'] != 'complete'
            or decision['missing_labels']
            or decision['requires_statement_review']
            or not labels
            or labels != list('abcdefgh'[:len(labels)])
            or [s['label'] for s in statements] != labels
            or any(s['correct_answer'] is not None for s in statements)):
        return None

    methods = {s['provenance']['method'] for s in statements}

    if methods == {'observed_table'}:
        ids = {s['statement_id'] for s in statements}

        if len(tables) != 1 or q['mcp_options']:
            return None

        t = tables[0]
        links = t['statement_links']

        if (t['status'] != 'complete' or t['issues']
                or len(links) != len(ids)
                or {l['statement_id'] for l in links} != ids):
            return None

        cells = _index(t['cells'], 'cell_id')
        by_id = _index(statements, 'statement_id')

        for link in links:
            st = by_id[link['statement_id']]
            cell = cells.get(link['cell_id'])

            if (not cell or link['label'] != st['label']
                    or cell['source_html'] != st['provenance']['source_cell']['source_html']
                    or any(cell[k] != st['provenance']['source_cell'][k]
                           for k in ('start_offset', 'end_offset'))
                    or t['source_text'][cell['start_offset']:cell['end_offset']] != cell['source_html']
                    or not cell['source_html'].startswith(st['label'] + ')')
                    or cell['source_html'][2:].strip() != _value(st['content'])
                    or st['provenance']['table_source'] != t['source_location']):
                return None

        positions = [
            i for i, b in enumerate(stem, 1)
            if t['owner_id'] == f"{q['composite_id']}:question_content:{i}"
        ]

        if len(positions) != 1 or not t['source_text']:
            return None

        i = positions[0] - 1
        raw = t['source_text']

        if (sum(b['value'].count(raw) for b in stem) != 1
                or raw not in stem[i]['value']):
            return None

        stem[i]['value'] = stem[i]['value'].replace(raw, '', 1).strip()

    elif methods <= {'observed_text', 'native_boundary_recovery'}:
        # The legacy parser can store multiple statements in one option.
        opts = q['mcp_options']
        starts = [o['label'].lower() for o in opts]

        if (not opts or any(k not in labels for k in starts)
                or starts != sorted(set(starts))
                or any(o.get('is_correct') for o in opts)):
            return None

        first = labels.index(starts[0])

        if first == 1:
            s = statements[0]
            tail = '\n' + _value(s['content'])

            if (s['provenance']['method'] != 'native_boundary_recovery'
                    or not s['provenance']['label_recovered']
                    or not stem or not stem[-1]['value'].endswith(tail)):
                return None

            stem[-1]['value'] = stem[-1]['value'][:-len(tail)]

        elif first != 0:
            return None

        for i, o in enumerate(opts):
            lo = labels.index(starts[i])

            hi = (
                labels.index(starts[i + 1])
                if i + 1 < len(opts)
                else len(labels)
            )

            if _value(o['content']) != '\n'.join(
                _value(s['content']) for s in statements[lo:hi]
            ):
                return None

    else:
        return None

    return [b for b in stem if b['value'].strip()] or None


def build_unified_model(
    questions,
    type_report,
    unified,
    fields,
    table_report,
    corrections=None,
    *,
    apply_previews=False,
):
    """Presentation adapter: legacy fields remain unchanged; opt-in previews only."""
    types = _index(type_report['decisions'], 'composite_id')
    statements = _index(unified['decisions'], 'composite_id')

    expected = expected_fields(questions, unified)
    actual = _index(fields, 'owner_id')

    require(
        set(actual) == set(expected),
        'Content field identity mismatch',
    )

    require(
        set(types) == {q['composite_id'] for q in questions}
        and len(types) == len(questions),
        'Question identity mismatch',
    )

    require(
        set(statements) == {
            k for k, t in types.items()
            if t['question_type'] == 'true_false'
        },
        'Statement identity mismatch',
    )

    block_ids = set()

    for owner, (role, source, _, _) in expected.items():
        f = actual[owner]

        require(
            f['scope'] == role
            and f['source_sha256'] == sha(source)
            and f['source_length'] == len(source),
            'Content identity mismatch',
        )

        cursor = 0

        for b in f['blocks']:
            lo, hi = b['start_offset'], b['end_offset']

            require(
                lo == cursor < hi <= len(source)
                and source[lo:hi] == b['source_text']
                and b['block_id'] not in block_ids,
                'Invalid content block',
            )

            cursor = hi
            block_ids.add(b['block_id'])

        require(
            cursor == len(source),
            'Incomplete content partition',
        )

    tables = _index(table_report['tables'], 'table_id')

    for bid, t in tables.items():
        require(
            t['owner_id'] in actual
            and any(
                b['block_id'] == bid
                and b['type'] == 'table'
                and b['source_text'] == t['source_text']
                for b in actual[t['owner_id']]['blocks']
            ),
            'Table identity mismatch',
        )

    require(
        set(tables) == {
            b['block_id']
            for f in fields
            for b in f['blocks']
            if b['type'] == 'table'
        },
        'Missing table report',
    )

    proposals = _index(
        (corrections or {'decisions': []})['decisions'],
        'owner_id',
    )

    for owner, r in proposals.items():
        require(
            owner in expected
            and r['source_sha256'] == actual[owner]['source_sha256'],
            'Correction identity mismatch',
        )

        p = r['proposal']

        if p is None:
            continue

        role, source, _, _ = expected[owner]
        lo, hi = p['start_offset'], p['end_offset']

        require(
            role == 'question_content'
            and r['status'] == 'preview_corrected'
            and r['applied_to_production'] is False
            and 0 <= lo < hi <= len(source)
            and source[lo:hi] == p['original_text']
            and source[:lo] + p['replacement'] + source[hi:] == p['preview_text']
            and sha(p['preview_text']) == p['preview_sha256'],
            'Invalid correction preview',
        )

    rows, contexts = [], {}
    previous_shared = None

    for q in questions:
        qid = q['composite_id']
        t = types[qid]
        kind = t['question_type']

        require(
            t['question_index'] == q['question_index'],
            'Question order mismatch',
        )

        d = statements.get(qid)
        issues = list(t['issues'])
        stem = deepcopy(q['question_content'])

        mode = (
            kind
            if kind in {
                'single_choice',
                'multiple_choice',
                'true_false',
                'short_answer',
            }
            else 'review'
        )

        shown_statements = []

        if d:
            require(
                d['question_index'] == q['question_index'],
                'Statement order mismatch',
            )

            local = [
                v for v in tables.values()
                if v['role'] == 'statement_table'
                and v['owner_id'].startswith(qid + ':question_content:')
            ]

            clean = _true_false_stem(q, d, local)

            if clean is None:
                mode = 'review'
                issues.append('statement_projection_unresolved')

            else:
                stem = clean
                shown_statements = deepcopy(d['statements'])

                issues = [
                    x for x in issues
                    if x != 'statement_extraction_pending'
                ]

        applied = []
        previews = []

        for i, b in enumerate(q['question_content'], 1):
            owner = f'{qid}:question_content:{i}'
            r = proposals.get(owner)

            if r and r['proposal'] is not None:
                previews.append(deepcopy(r))

                if apply_previews and not d:
                    stem[i - 1]['value'] = r['proposal']['preview_text']

                    if r['proposal']['rule'] == 'embedded_dot_below_letter_artifact':
                        stem[i - 1]['type'] = 'text'

                    applied.append(owner)

        refs = []

        for role in ('section_instruction', 'shared_passage'):
            value = q.get(role)

            if not value:
                if role == 'shared_passage':
                    previous_shared = None

                continue

            # Scope shared passages to contiguous runs, not global text hashes.
            if role == 'section_instruction':
                cid = f"section:{q['section_index']}:{sha(value)}"

            else:
                key = (q['section_index'], value)

                cid = (
                    previous_shared[1]
                    if previous_shared and previous_shared[0] == key
                    else f'shared:{qid}:{sha(value)}'
                )

                previous_shared = (key, cid)

            ctx = contexts.setdefault(
                cid,
                {
                    'scope': role,
                    'source_text': value,
                    'question_ids': [],
                },
            )

            ctx['question_ids'].append(qid)
            refs.append(cid)

        if kind in {'single_choice', 'multiple_choice'}:
            labels = [o['label'] for o in q['mcp_options']]

            if len(labels) < 2 or labels != list('ABCDEFGH'[:len(labels)]):
                mode = 'review'
                issues.append('choice_projection_unresolved')

        if kind == 'short_answer' and (q['mcp_options'] or q['match_pairs']):
            mode = 'review'
            issues.append('short_answer_projection_unresolved')

        rows.append({
            **deepcopy(q),
            'semantic_type': kind,

            'presentation': {
                'response_mode': mode,
                'question_content': stem,

                'options': (
                    deepcopy(q['mcp_options'])
                    if mode in {'single_choice', 'multiple_choice'}
                    else []
                ),

                'statements': shown_statements,
                'context_ids': refs,
                'issues': issues,

                'requires_review': bool(
                    issues
                    or mode == 'review'
                    or q.get('parser_warning')
                ),

                'correction_previews': previews,
                'applied_preview_owners': applied,
            },
        })

    return {
        'schema_version': 1,
        'questions': rows,
        'contexts': contexts,

        'response_modes': dict(
            Counter(q['presentation']['response_mode'] for q in rows)
        ),

        'total_statements': sum(
            len(q['presentation']['statements'])
            for q in rows
        ),

        'applied_previews': sum(
            len(q['presentation']['applied_preview_owners'])
            for q in rows
        ),
    }