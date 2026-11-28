/** Display-only cleanup of PDF line wrapping and explicit section headings. */

const STRUCTURED_CONTENT =
    /```|~~~|`|\$|\\[([]|<\/?(?:table|pre|code|div|img)\b|!\[/i;

const STRUCTURAL_START =
    /^(?:#{1,6}\s|[-–—*+•▪◦]\s+|(?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)[.):]\s+|\((?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)\)\s+(?![_\s])|(?:Question|Câu|Part|Phần|Section)\s+(?:\d+|[IVXLCDM]+)\b)/iu;

const SPEAKER_START =
    /^[\p{Lu}][\p{L}\p{M}.'’]*(?:[ \t]+[\p{Lu}][\p{L}\p{M}.'’]*){0,3}[ \t]*:/u;

const SOURCE_LINE =
    /^\s*\((?:Adapted\s+from|Source\s*:|Nguồn\s*:|Trích\s+từ)[^\n]*\)\s*$/iu;

const VI_SECTION =
    /^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*|__)?[ \t]*Phần\s+(?:[IVXLCDM]+|\d+)\s*[.:-]/iu;

const VI_RESPONSE_END =
    /(?:chọn\s+(?:một|1)\s+(?:phương\s+án|đáp\s+án|lựa\s+chọn)(?:\s+đúng)?(?:\s+duy\s+nhất)?|chọn\s+đúng\s+hoặc\s+sai|(?:tương\s+ứng\s+)?theo\s+hướng\s+dẫn\s+của\s+phiếu\s+trả\s+lời|trả\s+lời\s+ngắn)(?=$|[\s.:!?]|\*\*|__)/iu;

function normalizeSection(content: string): string {
    const text = content.trimStart();

    if (!VI_SECTION.test(text)) {
        return content;
    }

    const clean = text.replace(
        /^[ \t]*#{1,6}[ \t]+/,
        "",
    );

    const match = VI_RESPONSE_END.exec(
        clean.slice(0, 500),
    );

    if (!match) {
        return clean;
    }

    let end = match.index + match[0].length;

    const before = clean.slice(0, end);

    // Do not scan through a new question
    // or protected content.
    if (
        STRUCTURED_CONTENT.test(before)
        || /\n[ \t]*(?:Câu|Question)\s*\d+\s*[.:)]/iu.test(before)
    ) {
        return clean;
    }

    const closing =
        /^[ \t]*[.:!?]?(?:\*\*|__)?/.exec(
            clean.slice(end),
        );

    end += closing?.[0].length ?? 0;

    const instruction = clean
        .slice(0, end)
        .replace(/\s+/g, " ")
        .trim();

    const body = clean
        .slice(end)
        .trimStart();

    return body
        ? `${instruction}\n\n${body}`
        : instruction;
}

export function reflowPdfText(
    content: string,
): string {
    const normalized = normalizeSection(
        content.replace(/\r\n?/g, "\n"),
    );

    // Preserve formulas, tables, images and code.
    // Section normalization remains independent
    // of the question's content format.
    if (STRUCTURED_CONTENT.test(normalized)) {
        return normalized;
    }

    const lines = normalized.split("\n");

    let output = lines[0] ?? "";

    for (let i = 1; i < lines.length; i++) {
        const previous = lines[i - 1];
        const next = lines[i];
        const start = next.trimStart();

        // Preserve explicit paragraph boundaries.
        if (!previous.trim() || !next.trim()) {
            output += `\n${next}`;
            continue;
        }

        // Separate source attribution from prose.
        if (
            SOURCE_LINE.test(previous)
            || SOURCE_LINE.test(next)
        ) {
            output =
                `${output.trimEnd()}\n\n${start}`;

            continue;
        }

        const preserve =
            STRUCTURAL_START.test(start)
            || SPEAKER_START.test(start)
            || /^\s*#{1,6}\s/.test(previous)
            || /[:：]\s*$/.test(previous)
            || /\\$/.test(previous)
            || /^(?:\t| {4})/.test(next)
            || /\t|\|/.test(previous)
            || /\t|\|/.test(next);

        output = preserve
            ? `${output}\n${next}`
            : `${output.trimEnd()} ${start}`;
    }

    return output;
}