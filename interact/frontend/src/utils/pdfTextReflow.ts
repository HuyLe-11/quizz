/** Reflow physical PDF lines while retaining explicit structure. */

const STRUCTURED_CONTENT =
    /```|~~~|`|\$|\\[([]|<\/?(?:table|pre|code|div|img)\b|!\[/i;

const STRUCTURAL_START =
    /^(?:#{1,6}\s|[-–—*+•▪◦]\s+|(?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)[.):]\s+|\((?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)\)\s+(?![_\s])|(?:Question|Câu|Part|Phần|Section)\s+(?:\d+|[IVXLCDM]+)\b)/iu;

// Case-sensitive: lowercase prose such as
// "contradictory:" is not a speaker.
const SPEAKER_START =
    /^[\p{Lu}][\p{L}\p{M}.'’]*(?:[ \t]+[\p{Lu}][\p{L}\p{M}.'’]*){0,3}[ \t]*:/u;

const SOURCE_LINE =
    /^\s*\((?:Adapted\s+from|Source\s*:|Nguồn\s*:|Trích\s+từ)[^\n]*\)\s*$/iu;

export function reflowPdfText(content: string): string {
    if (STRUCTURED_CONTENT.test(content)) {
        return content;
    }

    const lines = content
        .replace(/\r\n?/g, "\n")
        .split("\n");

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

        // Keep source attribution separate from
        // both the passage and the question stem.
        if (
            SOURCE_LINE.test(previous)
            || SOURCE_LINE.test(next)
        ) {
            output = `${output.trimEnd()}\n\n${start}`;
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
