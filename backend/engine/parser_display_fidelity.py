"""Conservative presentation-only review and optional native correction previews."""
from __future__ import annotations

import os
import re

from .parser_content_blocks import tokenize_content
from .parser_formula_content import analyse_formula
from .parser_native_evidence import build_native_evidence
from .parser_question_scope import build_question_scope_report
from .parser_field_alignment import build_field_alignment
from .parser_correction_resolver import build_correction_report

SUSPICIOUS_ANGLE = re.compile(
    r'\\angle\s*\\pi(?![A-Za-z])'
)


def formula_review(values):
    issues = set()

    for text in values:
        for block in tokenize_content(text, 'review'):
            if block['type'] == 'formula':
                value = block['source_text']

                if analyse_formula(value)['status'] == 'invalid':
                    issues.add('invalid_formula_syntax')

                if SUSPICIOUS_ANGLE.search(value):
                    issues.add('ambiguous_angle_pi_notation')

            elif block['type'] == 'unknown' and any(
                'formula' in issue
                for issue in block['issues']
            ):
                issues.add('unresolved_formula_delimiter')

    return sorted(issues)


def optional_corrections(
    pdf,
    questions,
    unified,
    fields,
):
    if os.getenv(
        'QUIZPDF_ENABLE_NATIVE_PREVIEWS', '0'
    ) != '1':
        return None

    native = build_native_evidence(pdf)

    scope = build_question_scope_report(
        questions,
        native,
    )

    alignment = build_field_alignment(
        questions,
        unified,
        fields,
        native,
        scope,
    )

    return build_correction_report(
        fields,
        native,
        alignment,
    )