"""Read-only checks for a bounded subset of math-mode LaTeX."""
from __future__ import annotations

import re
from collections import Counter

TOKEN = re.compile(
    r"\\[A-Za-z]+|\\[\s\S]|%[^\n]*|\s+|.",
    re.S,
)

DELIMITERS = (
    ("$$", "$$", "display"),
    (r"\[", r"\]", "display"),
    (r"\(", r"\)", "inline"),
    ("$", "$", "inline"),
)

FORMULA_ISSUES = {
    "unclosed_formula_delimiter",
    "ambiguous_formula_delimiter",
    "empty_formula",
}

ARITY = dict.fromkeys(
    "frac dfrac tfrac binom overset underset stackrel".split(),
    2,
)

ARITY.update(
    dict.fromkeys(
        (
            "sqrt vec hat widehat bar overline underline "
            "dot ddot tilde widetilde overrightarrow overleftarrow "
            "text mathrm mathbf mathit mathsf mathtt mathcal "
            "mathbb mathfrak operatorname boxed xrightarrow xleftarrow"
        ).split(),
        1,
    )
)

OPTIONAL = {
    "sqrt",
    "xrightarrow",
    "xleftarrow",
}

KNOWN = set(ARITY) | set((
    "alpha beta gamma delta epsilon varepsilon zeta eta "
    "theta vartheta iota kappa lambda mu nu xi pi varpi "
    "rho varrho sigma varsigma tau upsilon phi varphi chi psi omega "
    "Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega "
    "sin cos tan cot sec csc arcsin arccos arctan "
    "sinh cosh log ln exp lim max min sup inf det gcd "
    "in notin forall exists neg subset subseteq supset supseteq "
    "cup cap emptyset setminus le leq ge geq ne neq approx equiv "
    "sim simeq propto "
    "pm mp times div cdot circ angle perp parallel infty "
    "sum prod int iint iiint oint partial nabla ldots cdots vdots ddots "
    "left right middle begin end lbrace rbrace langle rangle "
    "lvert rvert lVert rVert vert Vert lfloor rfloor lceil rceil "
    "to mapsto rightarrow leftarrow Rightarrow Leftarrow "
    "leftrightarrow Leftrightarrow longrightarrow longleftarrow "
    "Longrightarrow uparrow downarrow "
    "quad qquad limits nolimits displaystyle textstyle "
    "scriptstyle scriptscriptstyle prime"
).split())

ENVIRONMENTS = set((
    "array cases matrix pmatrix bmatrix Bmatrix "
    "vmatrix Vmatrix aligned alignedat gathered split smallmatrix"
).split())

SIZED = set(
    r"( ) [ ] . | / \{ \} \| \lbrace \rbrace "
    r"\langle \rangle \lvert \rvert \lVert \rVert "
    r"\vert \Vert \lfloor \rfloor \lceil \rceil "
    r"\uparrow \downarrow".split()
)


def _escaped(text, index):

    count = 0

    while index > 0 and text[index - 1] == "\\":

        count += 1

        index -= 1

    return count % 2 == 1


def analyse_formula(
    source,
    previous="",
    following="",
    tokenizer_issues=(),
):

    errors, warnings = set(), set()

    opening = closing = mode = None

    body = None

    for start, end, kind in DELIMITERS:

        if source.startswith(start):

            opening, closing, mode = start, end, kind

            stop = len(source) - len(end)

            if (
                stop >= len(start)
                and source.endswith(end)
                and not _escaped(source, stop)
            ):

                body = source[len(start):stop]

            break

    errors.update(
        set(tokenizer_issues) & FORMULA_ISSUES
    )

    commands = set()

    context = []

    if body is None:

        errors.add(
            "unclosed_or_missing_delimiter"
        )

    else:

        if not body.strip():

            errors.add("empty_formula")

        if mode == "inline" and "\n" in body:

            errors.add("multiline_inline_formula")

        tokens = []

        for m in TOKEN.finditer(body):

            t = m[0]

            if t.startswith("%"):

                warnings.add(
                    "latex_comment_requires_review"
                )

            elif not t.isspace():

                tokens.append(t)

        groups, stack = {}, []

        for i, t in enumerate(tokens):

            if t == "{":

                stack.append(i)

            elif t == "}":

                if not stack:

                    errors.add(
                        "unexpected_closing_brace"
                    )

                else:

                    groups[stack.pop()] = i

            elif t in {
                "$",
                r"\(",
                r"\)",
                r"\[",
                r"\]",
            }:

                errors.add(
                    "nested_math_delimiter"
                )

            elif t == "\\":

                errors.add("dangling_escape")

        if stack:

            errors.add("unclosed_brace")

        def argument(j):

            if (
                j >= len(tokens)

                or tokens[j] in {
                    "}",
                    "^",
                    "_",
                    "&",
                    r"\\",
                    r"\end",
                    r"\right",
                }
            ):

                return None

            if tokens[j] == "{":

                return (
                    groups[j] + 1

                    if j in groups

                    else None
                )

            return j + 1

        envs, left = [], []

        for i, t in enumerate(tokens):

            if t in {"^", "_"}:

                end = argument(i + 1)

                if end is None:

                    errors.add(
                        "missing_script_argument"
                    )

                elif (
                    not tokens[i + 1].startswith("\\")
                    and end < len(tokens)
                    and tokens[end] == t
                ):

                    errors.add(
                        "repeated_script_operator"
                    )

                elif (
                    not tokens[i + 1].startswith("\\")
                    and end < len(tokens)
                    and tokens[end] in {"^", "_"}
                ):

                    after = argument(end + 1)

                    if (
                        after is not None

                        and not tokens[end + 1].startswith("\\")

                        and after < len(tokens)

                        and tokens[after] == t
                    ):

                        errors.add(
                            "repeated_script_operator"
                        )

            if not re.fullmatch(
                r"\\[A-Za-z]+",
                t,
            ):

                continue

            name = t[1:]

            commands.add(name)

            if name not in KNOWN:

                warnings.add(
                    "unverified_command:" + name
                )

            if name in {"begin", "end"}:

                j = i + 1

                if j not in groups:

                    errors.add(
                        "missing_environment_name"
                    )

                    continue

                env = "".join(
                    tokens[j + 1:groups[j]]
                )

                if not re.fullmatch(
                    r"[A-Za-z]+\*?",
                    env,
                ):

                    errors.add(
                        "invalid_environment_name"
                    )

                if env not in ENVIRONMENTS:

                    warnings.add(
                        "unverified_environment:" + env
                    )

                if name == "begin":

                    envs.append(env)

                elif not envs or envs.pop() != env:

                    errors.add(
                        "environment_mismatch"
                    )

            if name in {
                "left",
                "right",
                "middle",
            }:

                if (
                    i + 1 >= len(tokens)

                    or tokens[i + 1] not in SIZED
                ):

                    warnings.add(
                        "unverified_sized_delimiter"
                    )

                if name == "left":

                    left.append(i)

                elif not left:

                    errors.add(
                        "unmatched_" + name
                    )

                elif name == "right":

                    left.pop()

            if name in ARITY:

                j = i + 1

                if (
                    name in OPTIONAL
                    and j < len(tokens)
                    and tokens[j] == "["
                ):

                    j += 1

                    while (
                        j < len(tokens)
                        and tokens[j] != "]"
                    ):

                        j = (
                            groups[j] + 1

                            if j in groups

                            else j + 1
                        )

                    if j == len(tokens):

                        warnings.add(
                            "unverified_optional_argument"
                        )

                        continue

                    j += 1

                for _ in range(ARITY[name]):

                    k = argument(j)

                    if k is None:

                        errors.add(
                            "missing_command_argument:" + name
                        )

                        break

                    if tokens[j] != "{":

                        warnings.add(
                            "unbraced_command_argument:" + name
                        )

                    j = k

        if envs:

            errors.add(
                "unclosed_environment"
            )

        if left:

            errors.add(
                "unclosed_left_delimiter"
            )

        if tokens and tokens[0] in {"^", "_"}:

            warnings.add(
                "leading_script_requires_context"
            )

            context.append(
                "leading_script"
            )

        if (
            re.fullmatch(
                r"\s*\\(?:underset|overset)"
                r"\s*\{[^{}]*\}\s*\{[A-Za-z]\}\s*",
                body,
            )

            and previous.rstrip()

            and following

            and previous.rstrip()[-1].isalpha()

            and following[0].isalpha()
        ):

            warnings.add(
                "possible_word_fragment"
            )

            context.append(
                "possible_word_fragment"
            )

    if errors:

        status = "invalid"

    elif warnings:

        status = "uncertain"

    else:

        status = "checks_passed"

    return {
        "mode": mode,

        "opening_delimiter": opening,

        "closing_delimiter": closing,

        "expression": body,

        "status": status,

        "errors": sorted(errors),

        "warnings": sorted(warnings),

        "commands": sorted(commands),

        "context": {
            "signals": context,

            "previous_text_suffix": previous[-64:],

            "following_text_prefix": following[:64:],
        },
    }


def build_formula_report(fields):

    rows = []

    for field in fields:

        blocks = field["blocks"]

        for i, b in enumerate(blocks):

            if not (
                b["type"] == "formula"

                or (
                    b["type"] == "unknown"

                    and set(b["issues"]) & FORMULA_ISSUES
                )
            ):

                continue

            previous = (
                blocks[i - 1]["source_text"]

                if i and blocks[i - 1]["type"] == "text"

                else ""
            )

            following = (
                blocks[i + 1]["source_text"]

                if (
                    i + 1 < len(blocks)

                    and blocks[i + 1]["type"] == "text"
                )

                else ""
            )

            result = analyse_formula(
                b["source_text"],

                previous,

                following,

                b["issues"],
            )

            rows.append({
                "owner_id": field["owner_id"],

                "scope": field["scope"],

                "block_id": b["block_id"],

                "source_text": b["source_text"],

                "source_type": b["type"],

                "start_offset": b["start_offset"],

                "end_offset": b["end_offset"],

                **result,
            })

    return {
        "schema_version": 1,

        "total_candidates": len(rows),

        "source_types": dict(
            Counter(
                r["source_type"]
                for r in rows
            )
        ),

        "modes": dict(
            Counter(
                r["mode"] or "unknown"
                for r in rows
            )
        ),

        "statuses": dict(
            Counter(
                r["status"]
                for r in rows
            )
        ),

        "errors": dict(
            Counter(
                e

                for r in rows

                for e in r["errors"]
            )
        ),

        "warnings": dict(
            Counter(
                w

                for r in rows

                for w in r["warnings"]
            )
        ),

        "decisions": rows,
    }