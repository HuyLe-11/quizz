/** Conservative display-only recovery. Stored OCR is never changed. */

export type MathRun = {
    text: string;
    math: boolean;
};

function groupEnd(
    text: string,
    start: number,
): number {
    const stack: string[] = [];

    for (
        let i = start;
        i < Math.min(text.length, start + 160);
        i++
    ) {
        const c = text[i];

        if (c === "{" || c === "[") {
            stack.push(c === "{" ? "}" : "]");

            if (stack.length > 6) return -1;
        } else if (c === "}" || c === "]") {
            if (stack.pop() !== c) return -1;

            if (!stack.length) return i + 1;
        }

        if (c === "\n" || c === "\r") {
            return -1;
        }
    }

    return -1;
}

function scriptEnd(
    text: string,
    start: number,
): number {
    const base =
        /^(?:\[[A-Za-z0-9_{}^+()-]+\]|[A-Z][A-Za-z0-9]{0,15}|[a-z])(?=[_^]\{)/
            .exec(text.slice(start, start + 160));

    if (!base) return -1;

    let end = start + base[0].length;

    const seen = new Set<string>();

    while (
        /^[_^]\{/.test(
            text.slice(end, end + 2),
        )
        ) {
        const symbol = text[end];

        if (seen.has(symbol)) return -1;

        seen.add(symbol);

        const stop = groupEnd(
            text,
            end + 1,
        );

        if (
            stop < 0
            || !/^[A-Za-z0-9_{}^+()-]+$/.test(
                text.slice(end + 2, stop - 1),
            )
        ) {
            return -1;
        }

        end = stop;
    }

    const candidate = text.slice(start, end);

    if (
        !seen.size
        || candidate.length > 160
        || /[\p{L}\p{N}_^{}\\]/u.test(
            text[end] ?? "",
        )
    ) {
        return -1;
    }

    let depth = 0;

    for (const c of candidate) {
        if (c === "{") depth++;

        if (c === "}" && --depth < 0) {
            return -1;
        }

        if (depth > 6) return -1;
    }

    return depth === 0 ? end : -1;
}

function arrowEnd(
    text: string,
    start: number,
): number {
    const command =
        /^\\x(?:left|right)arrow(?![A-Za-z])/
            .exec(text.slice(start, start + 20));

    if (!command) return -1;

    let i = start + command[0].length;

    if (text[i] === "[") {
        i = groupEnd(text, i);

        if (i < 0) return -1;
    }

    if (text[i] !== "{") return -1;

    const end = groupEnd(text, i);

    if (
        end < 0
        || end - start > 160
    ) {
        return -1;
    }

    const args = text.slice(
        start + command[0].length,
        end,
    );

    if (
        !/^[A-Za-z0-9_{}^+()[\] .-]+$/.test(
            args.replace(/\\text\b/g, ""),
        )
    ) {
        return -1;
    }

    return end;
}

export function splitBareMath(
    text: string,
): MathRun[] {
    // Do not reinterpret incomplete math,
    // code fragments, or URLs.

    if (/[$`]|\\[()[\]]|:\/\//.test(text)) {
        return [{ text, math: false }];
    }

    const runs: MathRun[] = [];

    let cursor = 0;

    for (let i = 0; i < text.length; i++) {
        if (
            i
            && /[\p{L}\p{N}_^{}\\/]/u.test(
                text[i - 1],
            )
        ) {
            continue;
        }

        const end =
            text[i] === "\\"
                ? arrowEnd(text, i)
                : scriptEnd(text, i);

        if (end < 0) continue;

        if (i > cursor) {
            runs.push({
                text: text.slice(cursor, i),
                math: false,
            });
        }

        runs.push({
            text: text.slice(i, end),
            math: true,
        });

        cursor = end;
        i = end - 1;
    }

    if (cursor < text.length) {
        runs.push({
            text: text.slice(cursor),
            math: false,
        });
    }

    return runs;
}

export function normalizeMathProse(
    expression: string,
): string {
    const m =
        /^(\s*)([\p{L}\p{M}]+)([ \t]+)(.+)$/u
            .exec(expression);

    if (
        !m
        || !Array.from(m[2]).some(
            (char) => char.charCodeAt(0) > 0x7F,
        )
        || !/^[\p{Script=Latin}\p{M}]+$/u.test(m[2])
    ) {
        return expression;
    }

    const tail = m[4].trimEnd();

    if (scriptEnd(tail, 0) !== tail.length) {
        return expression;
    }

    return `${m[1]}\\text{${m[2]}${m[3]}}${m[4]}`;
}