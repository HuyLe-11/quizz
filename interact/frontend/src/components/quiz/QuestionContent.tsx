import React, { useMemo } from "react";

import hljs from "highlight.js/lib/core";
import javascript from "highlight.js/lib/languages/javascript";
import python from "highlight.js/lib/languages/python";
import xml from "highlight.js/lib/languages/xml";
import css from "highlight.js/lib/languages/css";
import bash from "highlight.js/lib/languages/bash";
import json from "highlight.js/lib/languages/json";

import "highlight.js/styles/github-dark.css";

import katex from "katex";
import "katex/dist/katex.min.css";

import { parseFlatTable } from "../../utils/flatTable";
import {
    splitBareMath,
    normalizeMathProse,
} from "../../utils/displayMath";
import { splitUnderlineRuns } from "../../utils/underlineRuns";

hljs.registerLanguage("javascript", javascript);
hljs.registerLanguage("python", python);
hljs.registerLanguage("xml", xml);
hljs.registerLanguage("css", css);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("json", json);

interface QuestionContentProps {
    content: string;
    className?: string;
    inlineImages?: Record<string, string>;
}

const MARKDOWN_HEADING =
    /^[ \t]*#{1,6}[ \t]+/;

const READING_START =
    /^(?:\*\*|__)?\s*Read\s+(?:the\s+)?(?:following\s+)?(?:passage|text|flyer|leaflet|notice|advertisement|brochure)\b/iu;

const INSTRUCTION_START =
    /^(?:\*\*|__)?\s*(?:Mark\s+the\s+letter\b|Read\s+(?:the\s+)?(?:following\s+)?(?:passage|text|flyer|leaflet|notice|advertisement|brochure)\b|Choose\s+the\s+(?:best|correct)\b|Select\s+the\s+(?:best|correct)\b|Identify\s+the\b|Chọn\s+(?:đáp\s+án|câu|phương\s+án)|Đọc\s+(?:đoạn|bài)|Phần\s+(?:[IVXLCDM]+|\d+)\s*[.:-]|Câu\s+trắc\s+nghiệm|Thí\s+sinh\s+(?:trả\s+lời|chọn|làm)|Trong\s+mỗi\s+ý)/iu;

const VI_SECTION =
    /^(?:\*\*|__)?\s*(?:Phần\s+(?:[IVXLCDM]+|\d+)\s*[.:-]|Câu\s+trắc\s+nghiệm|Thí\s+sinh\s+(?:trả\s+lời|chọn|làm)|Trong\s+mỗi\s+ý)/iu;

const VI_CONTINUATION =
    /^(?:Thí\s+sinh|Mỗi\s+câu(?:\s+hỏi)?|Trong\s+mỗi\s+ý|Ở\s+mỗi\s+câu|Đối\s+với\s+mỗi\s+câu)\s/iu;

const INSTRUCTION_END =
    /(?:\b(?:following\s+(?:questions|exchanges|sentences|items)|(?:numbered\s+)?blanks|questions|items)\s+(?:from\s+)?\d+\s*(?:to|[-–—])\s*\d+|\bfollowing\s+(?:questions|exchanges|sentences|items)|\bquestions\s+below|\b(?:correct|best)\s+answer)\s*[.:]?\s*$/i;

const VI_RESPONSE_END =
    /(?:chọn\s+(?:một|1)\s+(?:phương\s+án|đáp\s+án|lựa\s+chọn)(?:\s+đúng)?(?:\s+duy\s+nhất)?|chọn\s+đúng\s+hoặc\s+sai|(?:tương\s+ứng\s+)?theo\s+hướng\s+dẫn\s+của\s+phiếu\s+trả\s+lời|trả\s+lời\s+ngắn)(?=$|[\s.:!?]|\*\*|__)/iu;

const QUESTION_START =
    /^(?:Question|Câu)\s+\d+\b/i;

const SPEAKER_MARKER =
    String.raw`[-–—][ \t]+[\p{Lu}][\p{L}\p{M}.'’]*(?:[ \t]+[\p{Lu}][\p{L}\p{M}.'’]*){0,3}[ \t]*:`;

const SPEAKER_START =
    /^[\p{Lu}][\p{L}\p{M}.'’]*(?:[ \t]+[\p{Lu}][\p{L}\p{M}.'’]*){0,3}[ \t]*:/u;

const PROTECTED =
    /```|~~~|`|\$|\\[[(]|<\/?(?:table|pre|code|div|img)\b|!\[/i;

const STRUCTURAL_START =
    /^(?:#{1,6}\s|[-–—*+•▪◦]\s+|(?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)[.):]\s+|\((?:\d{1,4}|[A-Ha-h]|[IVXLCDM]+)\)\s+(?![_\s])|(?:Question|Câu|Part|Phần|Section)\s+(?:\d+|[IVXLCDM]+)\b)/iu;

const SOURCE =
    /\((?:Adapted\s+from|Source\s*:|Nguồn\s*:|Trích\s+từ)[^()\n]*\)/giu;

const FOOTER =
    /^[ \t]*[-–—•]?[ \t]*Thí sinh không được sử dụng tài liệu[.;]?[ \t]*\n(?:[ \t]*\n)*[ \t]*[-–—•]?[ \t]*Giám thị không giải thích gì thêm[.;]?[ \t]*(?=\n|$)/imu;

const CREDIT =
    /^[ \t]*[-–—•]?[ \t]*Biên tập:[^\n]*(?:\n|$)/iu;

const ANSWER_KEY =
    /^(?:\[Bảng phức tạp: xem PDF gốc\]\s*)?(?:<(?:table|tbody|thead|tr|td|th)\b[^>]*>\s*)*(?:ĐÁP ÁN(?:\s+THAM KHẢO)?|ANSWER KEY)(?=$|[\s:<])/iu;

const ITEM =
    /^([ \t]*)(?:[-–—*•▪◦●][ \t]*)?([\p{Lu}][\p{L}\p{M}’-]*(?:[ \t]+[\p{L}\p{M}’-]+){0,2}):[ \t]+(\S.*)$/u;


/**
 * Remove an explicit administrative exam suffix.
 * Preserve legitimate tables and protected code.
 */
function trimExamFooter(content: string): string {
    if (/```|~~~/.test(content)) {
        return content;
    }

    const match = FOOTER.exec(content);

    if (!match) {
        return content;
    }

    const prefix = content
        .slice(0, match.index)
        .trimEnd();

    const openTables =
        prefix.match(/<table\b/gi)?.length ?? 0;

    const closedTables =
        prefix.match(/<\/table\s*>/gi)?.length ?? 0;

    if (
        !prefix
        || openTables !== closedTables
    ) {
        return content;
    }

    const tail = content
        .slice(match.index + match[0].length)
        .trim()
        .replace(CREDIT, "")
        .trim();

    return !tail || ANSWER_KEY.test(tail)
        ? prefix
        : content;
}


/**
 * Separate Vietnamese section instructions.
 */
function normalizeVietnameseInstruction(
    content: string,
): string {
    const text = content.trimStart();

    const clean = text.replace(
        MARKDOWN_HEADING,
        "",
    );

    if (!VI_SECTION.test(clean)) {
        return content;
    }

    const match = VI_RESPONSE_END.exec(
        clean.slice(0, 500),
    );

    if (!match) {
        return clean;
    }

    let end = match.index + match[0].length;

    const before = clean.slice(0, end);

    if (
        PROTECTED.test(before)
        || /\n[ \t]*(?:Câu|Question)\s*\d+\s*[.:)]/iu.test(
            before,
        )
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


/**
 * Separate explicit instructions from the question.
 */
function separateInstruction(
    content: string,
): string {
    const normalized =
        normalizeVietnameseInstruction(content);

    const lines = normalized.split("\n");

    const start = lines.findIndex(
        line => line.trim() !== "",
    );

    if (start === -1) {
        return normalized;
    }

    const first = lines[start].trim();

    const marked =
        MARKDOWN_HEADING.test(first);

    const heading = first.replace(
        MARKDOWN_HEADING,
        "",
    );

    if (!INSTRUCTION_START.test(heading)) {
        return normalized;
    }

    const vietnameseSection =
        VI_SECTION.test(heading);

    if (marked) {
        lines[start] = heading.replace(
            /[ \t]+#{1,6}[ \t]*$/,
            "",
        );
    }

    const limit = Math.min(
        lines.length - 1,
        start + 8,
    );

    let boundary = -1;
    let continuationFound = false;

    for (let i = start; i < limit; i++) {
        const line = lines[i].trim();

        if (
            !line
            || line.startsWith("```")
        ) {
            break;
        }

        if (
            i > start
            && QUESTION_START.test(line)
        ) {
            break;
        }

        const ending = lines
            .slice(start, i + 1)
            .join(" ")
            .replace(/(?:\*\*|__)$/, "")
            .trimEnd();

        const nextLine =
            lines[i + 1].trim();

        if (
            !nextLine
            || nextLine.startsWith("```")
        ) {
            break;
        }

        if (
            vietnameseSection
            && VI_CONTINUATION.test(nextLine)
        ) {
            continuationFound = true;
            continue;
        }

        const hasKnownEnding =
            INSTRUCTION_END.test(ending);

        const vietnameseEnding =
            vietnameseSection
            && /(?:một\s+(?:phương\s+án|đáp\s+án)|chọn\s+đúng\s+hoặc\s+sai|trả\s+lời\s+ngắn)[.:]?\s*$/iu.test(
                ending,
            );

        const hasPunctuation =
            i === start
            && /[.:]$/.test(ending);

        if (
            hasKnownEnding
            || vietnameseEnding
            || hasPunctuation
            || QUESTION_START.test(nextLine)
        ) {
            boundary = i;
            break;
        }

        if (/[.!?:]$/.test(ending)) {
            break;
        }
    }

    if (
        boundary === -1
        && marked
        && !continuationFound
    ) {
        boundary = start;
    }

    if (
        boundary !== -1
        && lines[boundary + 1]?.trim()
    ) {
        lines.splice(
            boundary + 1,
            0,
            "",
        );
    }

    return lines.join("\n");
}


/**
 * Preserve clearly identified dialogue turns.
 */
function separateDialogue(
    content: string,
): string {
    if (/```|\$|!\[|`/.test(content)) {
        return content;
    }

    const firstParagraph = content
        .trimStart()
        .split(/\n[ \t]*\n/, 1)[0];

    const instruction =
        INSTRUCTION_START.test(firstParagraph)
        && /\b(?:exchanges|dialogues?|conversations?)\b/i.test(
            firstParagraph,
        );

    const markers = [
        ...content.matchAll(
            new RegExp(
                String.raw`(?:^|\s)${SPEAKER_MARKER}`,
                "gu",
            ),
        ),
    ];

    const quoted = [
        ...content.matchAll(
            new RegExp(
                String.raw`(?:^|\s)${SPEAKER_MARKER}[ \t]*["“‘']`,
                "gu",
            ),
        ),
    ];

    if (
        markers.length < 2
        || (
            !instruction
            && quoted.length < 2
        )
    ) {
        return content;
    }

    return content.replace(
        new RegExp(
            String.raw`(\S)[ \t]+(?=${SPEAKER_MARKER})`,
            "gu",
        ),
        "$1\n",
    );
}


/**
 * Restore reading paragraph spacing and consistent
 * list formatting in flyers, notices and leaflets.
 */
function separateReadingPassage(
    content: string,
): string {
    if (
        !READING_START.test(
            content
                .trimStart()
                .replace(MARKDOWN_HEADING, ""),
        )
        || PROTECTED.test(content)
    ) {
        return content;
    }

    const text = content.replace(
        SOURCE,
        source => `\n\n${source}\n\n`,
    );

    const lines = text.split("\n");

    const first = text
        .trimStart()
        .split(/\n[ \t]*\n/, 1)[0];

    const isFlyer =
        /\b(?:flyer|leaflet|notice|advertisement|brochure)\b/iu.test(
            first,
        );

    const items = lines.map(
        line => ITEM.exec(line),
    );

    const labels = new Set(
        items.flatMap(
            item => item
                ? [item[2].toLowerCase()]
                : [],
        ),
    );

    const isList =
        isFlyer
        && labels.size >= 2
        && lines.some(
            line =>
                /^[ \t]*[-–—*•▪◦●][ \t]*\p{Lu}/u.test(line)
                && ITEM.test(line),
        );

    const result: string[] = [];

    for (let i = 0; i < lines.length; i++) {
        const current = lines[i];

        const previous = (
            lines[i - 1] ?? ""
        ).trim();

        const value = current.trim();

        const item = isList
            ? items[i]
            : null;

        const paragraphBoundary =
            /[.!?]["”']?$/.test(previous)
            && /^\p{Lu}/u.test(value)
            && previous.length > 25;

        if (
            i > 0
            && previous
            && value
            && (
                item
                || MARKDOWN_HEADING.test(value)
                || MARKDOWN_HEADING.test(previous)
                || paragraphBoundary
            )
        ) {
            result.push("");
        }

        result.push(
            item
                ? `• ${item[2]}: ${item[3]}`
                : current,
        );
    }

    return result
        .join("\n")
        .replace(
            /\n[ \t]*\n(?:[ \t]*\n)+/g,
            "\n\n",
        )
        .trim();
}


/**
 * Join physical PDF line wraps in ordinary prose.
 */
function reflowPlainContent(
    content: string,
): string {
    if (
        PROTECTED.test(content)
        || READING_START.test(
            content.trimStart(),
        )
    ) {
        return content;
    }

    const lines = content.split("\n");

    let result = lines[0] ?? "";

    for (let i = 1; i < lines.length; i++) {
        const previous = lines[i - 1];
        const next = lines[i];
        const start = next.trimStart();

        if (
            !previous.trim()
            || !next.trim()
        ) {
            result += `\n${next}`;
            continue;
        }

        const preserve =
            STRUCTURAL_START.test(start)
            || SPEAKER_START.test(start)
            || MARKDOWN_HEADING.test(previous)
            || /[:：]\s*$/.test(previous)
            || /\\$/.test(previous)
            || /^(?:\t| {4})/.test(next)
            || /\t|\|/.test(previous)
            || /\t|\|/.test(next);

        result = preserve
            ? `${result}\n${next}`
            : `${result.trimEnd()} ${start}`;
    }

    return result;
}


function prepareDisplayContent(
    content: string,
): string {
    const normalized = content.replace(
        /\r\n?/g,
        "\n",
    );

    const cleaned =
        trimExamFooter(normalized);

    const instruction =
        separateInstruction(cleaned);

    const dialogue =
        separateDialogue(instruction);

    const reading =
        separateReadingPassage(dialogue);

    return reflowPlainContent(reading);
}


/**
 * Render text with confirmed PDF underlines.
 */
function renderTextLine(
    text: string,
    key: string,
): React.ReactNode[] {
    return splitUnderlineRuns(text).map(
        (run, index) => {
            if (run.underlined) {
                return (
                    <span
                        key={`${key}-${index}`}
                        style={{
                            textDecorationLine: "underline",
                            textDecorationThickness: "1px",
                            textUnderlineOffset: "0.13em",
                            textDecorationSkipInk: "none",
                        }}
                    >
                        {run.text}
                    </span>
                );
            }

            return (
                <React.Fragment
                    key={`${key}-${index}`}
                >
                    {run.text}
                </React.Fragment>
            );
        },
    );
}


function renderPlainText(
    text: string,
    key: string,
): React.ReactNode[] {
    const lines = text.split("\n");

    const result: React.ReactNode[] = [];

    lines.forEach((line, index) => {
        const heading =
            MARKDOWN_HEADING.test(line);

        const value = heading
            ? line.replace(
                MARKDOWN_HEADING,
                "",
            )
            : line;

        const nodes = splitBareMath(value)
            .flatMap<React.ReactNode>(
                (run, ri) => {
                    const id =
                        `${key}-line-${index}-${ri}`;

                    if (!run.math) {
                        return renderTextLine(
                            run.text,
                            id,
                        );
                    }

                    try {
                        const html =
                            katex.renderToString(
                                run.text,
                                {
                                    throwOnError: true,
                                    trust: false,
                                },
                            );

                        return [
                            <span
                                key={id}
                                dangerouslySetInnerHTML={{
                                    __html: html,
                                }}
                            />,
                        ];

                    } catch {
                        return renderTextLine(
                            run.text,
                            id,
                        );
                    }
                },
            );

        if (heading) {
            result.push(
                <strong
                    key={`${key}-heading-${index}`}
                >
                    {nodes}
                </strong>,
            );
        } else {
            result.push(...nodes);
        }

        if (index !== lines.length - 1) {
            result.push(
                <br
                    key={`${key}-break-${index}`}
                />,
            );
        }
    });

    return result;
}


/**
 * Render supported formulas, images, tables and
 * inline markup without trusting arbitrary HTML.
 */
function parseInline(
    text: string,
    keyPrefix: string,
    inlineImages: Record<string, string> = {},
): React.ReactNode[] {
    const result: React.ReactNode[] = [];

    const tokens =
        /\$\$([\s\S]*?)\$\$|\$([^\n$]+?)\$|!\[(.*?)\]\((.*?)\)|(<table\b[^>]*>[\s\S]*?<\/table\s*>)|(<div\b[^>]*>\s*<img\b[^>]*>\s*<\/div\s*>|<img\b[^>]*>)|<(sub|sup)>([^<>]*)<\/\7\s*>|<div\s+style=["']text-align:\s*center;?["']\s*>([^<>]*)<\/div\s*>|\\\(([^\n]*?)\\\)|\\\[([\s\S]*?)\\\]|`([^`\n]+)`/gi;

    const image = (
        path: string | undefined,
        key: string,
    ): React.ReactNode => {
        const url =
            path
            && Object.prototype.hasOwnProperty.call(
                inlineImages,
                path,
            )
                ? inlineImages[path]
                : undefined;

        if (!url) {
            return (
                <span
                    key={key}
                    className="text-sm text-[var(--color-text-muted)]"
                >
                    [Hình ảnh: xem ảnh PDF gốc]
                </span>
            );
        }

        return (
            <img
                key={key}
                src={url}
                alt="Hình minh họa từ PDF"
                loading="lazy"
                className="my-2 max-w-full h-auto rounded bg-white"
            />
        );
    };

    let previous = 0;
    let match: RegExpExecArray | null;
    let index = 0;

    while ((match = tokens.exec(text)) !== null) {
        if (match.index > previous) {
            result.push(
                ...renderPlainText(
                    text.slice(
                        previous,
                        match.index,
                    ),
                    `${keyPrefix}-${index}-plain`,
                ),
            );
        }

        if (
            match[1] !== undefined
            || match[11] !== undefined
        ) {
            const formula =
                match[1] ?? match[11];

            const html =
                katex.renderToString(
                    normalizeMathProse(formula),
                    {
                        displayMode: true,
                        throwOnError: false,
                        trust: false,
                    },
                );

            result.push(
                <div
                    key={`${keyPrefix}-${index}-block-math`}
                    className="my-2 overflow-x-auto"
                    dangerouslySetInnerHTML={{
                        __html: html,
                    }}
                />,
            );

        } else if (
            match[2] !== undefined
            || match[10] !== undefined
        ) {
            const formula =
                match[2] ?? match[10];

            const html =
                katex.renderToString(
                    normalizeMathProse(formula),
                    {
                        displayMode: false,
                        throwOnError: false,
                        trust: false,
                    },
                );

            result.push(
                <span
                    key={`${keyPrefix}-${index}-inline-math`}
                    dangerouslySetInnerHTML={{
                        __html: html,
                    }}
                />,
            );

        } else if (match[4] !== undefined) {
            result.push(
                image(
                    match[4],
                    `${keyPrefix}-${index}-image`,
                ),
            );

        } else if (match[5] !== undefined) {
            const rows =
                parseFlatTable(match[5]);

            if (!rows) {
                result.push(
                    <div
                        key={`${keyPrefix}-${index}-table-review`}
                        className="my-3"
                    >
                        <div className="text-sm text-[var(--color-text-muted)]">
                            [Bảng phức tạp: xem PDF gốc]
                        </div>

                        <details className="mt-2 text-xs">
                            <summary className="cursor-pointer">
                                Xem dữ liệu bảng đã nhận diện
                            </summary>

                            <pre className="mt-2 whitespace-pre-wrap break-all">
                                {match[5]}
                            </pre>
                        </details>
                    </div>,
                );

            } else {
                result.push(
                    <div
                        key={`${keyPrefix}-${index}-table`}
                        className="my-3 overflow-x-auto"
                    >
                        <table className="w-full border-collapse text-sm">
                            <tbody>
                            {rows.map((row, ri) => (
                                <tr key={ri}>
                                    {row.map((cell, ci) => {
                                        const Cell =
                                            cell.header
                                                ? "th"
                                                : "td";

                                        return (
                                            <Cell
                                                key={ci}
                                                className="border border-[var(--color-border)] p-2"
                                            >
                                                {parseInline(
                                                    cell.text,
                                                    `${keyPrefix}-${index}-${ri}-${ci}`,
                                                    inlineImages,
                                                )}
                                            </Cell>
                                        );
                                    })}
                                </tr>
                            ))}
                            </tbody>
                        </table>
                    </div>,
                );
            }

        } else if (match[6] !== undefined) {
            const src =
                /\bsrc\s*=\s*["']([^"']+)["']/i.exec(
                    match[6],
                )?.[1];

            result.push(
                image(
                    src,
                    `${keyPrefix}-${index}-image`,
                ),
            );

        } else if (match[7] !== undefined) {
            const Tag =
                match[7].toLowerCase() === "sub"
                    ? "sub"
                    : "sup";

            result.push(
                <Tag
                    key={`${keyPrefix}-${index}-script`}
                >
                    {match[8]}
                </Tag>,
            );

        } else if (match[9] !== undefined) {
            result.push(
                <div
                    key={`${keyPrefix}-${index}-center`}
                    className="text-center"
                >
                    {parseInline(
                        match[9],
                        `${keyPrefix}-${index}-center`,
                        inlineImages,
                    )}
                </div>,
            );

        } else if (match[12] !== undefined) {
            result.push(
                <code
                    key={`${keyPrefix}-${index}-code`}
                >
                    {match[12]}
                </code>,
            );
        }

        previous = tokens.lastIndex;
        index++;
    }

    if (previous < text.length) {
        result.push(
            ...renderPlainText(
                text.slice(previous),
                `${keyPrefix}-tail`,
            ),
        );
    }

    return result;
}


/**
 * Parse fenced code blocks before inline content.
 */
function parseContent(
    text: string,
    inlineImages?: Record<string, string>,
): React.ReactNode[] {
    if (!text) {
        return [];
    }

    const result: React.ReactNode[] = [];

    const codeBlocks =
        /```(\w*)\n([\s\S]*?)```/g;

    let previous = 0;
    let match: RegExpExecArray | null;
    let index = 0;

    while ((match = codeBlocks.exec(text)) !== null) {
        if (match.index > previous) {
            result.push(
                ...parseInline(
                    text.slice(
                        previous,
                        match.index,
                    ),
                    `before-code-${index}`,
                    inlineImages,
                ),
            );
        }

        const language =
            match[1] || "plaintext";

        const source = match[2];

        let highlighted = source
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");

        try {
            highlighted =
                hljs.getLanguage(language)
                    ? hljs.highlight(
                        source,
                        { language },
                    ).value
                    : hljs.highlightAuto(
                        source,
                    ).value;

        } catch {
            // Keep escaped code when highlighting fails.
        }

        result.push(
            <pre
                key={`code-${index}`}
                className="my-3 relative group"
            >
                <code
                    className={`hljs language-${language} block overflow-x-auto p-4 rounded-md text-sm`}
                    dangerouslySetInnerHTML={{
                        __html: highlighted,
                    }}
                />
            </pre>,
        );

        previous = codeBlocks.lastIndex;
        index++;
    }

    if (previous < text.length) {
        result.push(
            ...parseInline(
                text.slice(previous),
                `tail-${index}`,
                inlineImages,
            ),
        );
    }

    return result;
}


/**
 * Main question content renderer.
 */
export function QuestionContent({
                                    content,
                                    className = "",
                                    inlineImages,
                                }: QuestionContentProps) {
    const renderedContent = useMemo(
        () => parseContent(
            prepareDisplayContent(content),
            inlineImages,
        ),
        [content, inlineImages],
    );

    return (
        <div
            className={`leading-relaxed break-words ${className}`}
        >
            {renderedContent}
        </div>
    );
}