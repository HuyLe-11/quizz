export type ReflowBlock =
    | { kind: "instruction"; text: string }
    | { kind: "paragraph"; text: string }
    | { kind: "source"; text: string }
    | { kind: "question"; text: string };

const ADAPTED_RE = /^\(Adapted from.*\)$/i;
const QUESTION_TRAIL_RE =
    /^(The word .*|The phrase .*|According to the passage.*|What does .*|What can be inferred.*|Which of the following.*|The main idea of the passage.*|The passage mainly discusses.*|The underlined part.*|The word .* refers to.*|The word .* is closest in meaning to.*|The word .* is OPPOSITE in meaning to.*)$/i;
const SECTION_RE =
    /^(PHẦN\s+[IVXLC]+\.?|PART\s+\d+\.?|Read the following|Read the passage|Mark the letter|In each question)/i;
const APPENDIX_RE =
    /(\[Bảng phụ lục.*$|Mã đề:.*$|<table.*$|<tr>.*$|<td.*$|<\/table>.*$|Biên tập:.*$|- Thí sinh không được sử dụng tài liệu.*$|- Giám thị không giải thích gì thêm.*$)/gims;
const CONTROL_LINE_RE =
    /^(-\s*Thí sinh.*|-+\s*Giám thị.*|Câu hỏi cần đối chiếu PDF.*|Nhận diện đáp án được đánh dấu đỏ.*|Tạo ảnh câu hỏi.*)$/i;

function stripHtml(text: string): string {
    return (text || "")
        .replace(/<br\s*\/?>/gi, "\n")
        .replace(/<table[\s\S]*?<\/table>/gi, "")
        .replace(/<\/?(div|span|p|strong|em|sub|sup)[^>]*>/gi, "");
}

function normalizeText(text: string): string {
    return stripHtml(text)
        .replace(/\r\n/g, "\n")
        .replace(/\r/g, "\n")
        .replace(/\u00a0/g, " ")
        .replace(/^\s{0,3}#{1,6}\s*/gm, "")
        .replace(APPENDIX_RE, "")
        .replace(/[ \t]+/g, " ")
        .replace(/\s+([,.;:!?])/g, "$1")
        .replace(/\n{3,}/g, "\n\n")
        .trim();
}

export function sanitizeOptionText(text?: string | null): string {
    const normalized = normalizeText(text || "");
    if (!normalized) return "";

    const lines = normalized
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean)
        .filter((line) => !CONTROL_LINE_RE.test(line))
        .filter((line) => !SECTION_RE.test(line))
        .filter((line) => !line.startsWith("[Hình ảnh:"));

    return lines.join(" ").replace(/\s{2,}/g, " ").trim();
}

function splitInstructionAndBody(text: string): { instruction: string; body: string } {
    const normalized = normalizeText(text);
    if (!normalized) return { instruction: "", body: "" };

    const lines = normalized
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean);

    const instructionLines: string[] = [];
    const bodyLines: string[] = [];
    let bodyStarted = false;

    for (const line of lines) {
        if (!bodyStarted && SECTION_RE.test(line)) {
            instructionLines.push(line);
            continue;
        }

        if (
            !bodyStarted &&
            (line.startsWith("[") ||
                /^\(\d+\)/.test(line) ||
                /^(A|B|C|D)\./.test(line) ||
                line.length > 40)
        ) {
            bodyStarted = true;
        }

        if (bodyStarted) bodyLines.push(line);
        else instructionLines.push(line);
    }

    return {
        instruction: instructionLines.join("\n").trim(),
        body: bodyLines.join("\n").trim(),
    };
}

function paragraphize(body: string): string[] {
    if (!body) return [];

    const rawLines = body.split("\n").map((x) => x.trim());
    const paragraphs: string[] = [];
    let buffer: string[] = [];

    const flush = () => {
        if (!buffer.length) return;
        const paragraph = buffer.join(" ").replace(/\s{2,}/g, " ").trim();
        if (paragraph) paragraphs.push(paragraph);
        buffer = [];
    };

    for (const line of rawLines) {
        if (!line) {
            flush();
            continue;
        }
        if (CONTROL_LINE_RE.test(line)) continue;
        if (SECTION_RE.test(line)) continue;

        if (ADAPTED_RE.test(line) || QUESTION_TRAIL_RE.test(line)) {
            flush();
            paragraphs.push(line);
            continue;
        }

        const previous = buffer[buffer.length - 1] || "";
        const shouldBreak =
            !!previous &&
            /[.:!?]$/.test(previous) &&
            /^[A-Z"(]/.test(line) &&
            previous.length > 60;

        if (shouldBreak) flush();
        buffer.push(line);
    }

    flush();
    return paragraphs;
}

export function reflowQuestionText(text?: string | null): ReflowBlock[] {
    const normalized = normalizeText(text || "");
    if (!normalized) return [];

    const { instruction, body } = splitInstructionAndBody(normalized);
    const parts = paragraphize(body);

    const blocks: ReflowBlock[] = [];

    if (instruction) {
        blocks.push({ kind: "instruction", text: instruction });
    }

    let sourceIndex = -1;
    for (let i = 0; i < parts.length; i += 1) {
        if (ADAPTED_RE.test(parts[i])) {
            sourceIndex = i;
            break;
        }
    }

    if (sourceIndex >= 0) {
        const before = parts.slice(0, sourceIndex);
        const source = parts[sourceIndex];
        const after = parts.slice(sourceIndex + 1);

        for (const p of before) {
            blocks.push({ kind: "paragraph", text: p });
        }

        blocks.push({ kind: "source", text: source });

        if (after.length > 0 && QUESTION_TRAIL_RE.test(after[0])) {
            blocks.push({ kind: "question", text: after[0] });
            for (const p of after.slice(1)) {
                blocks.push({ kind: "paragraph", text: p });
            }
        } else {
            for (const p of after) {
                blocks.push({ kind: "paragraph", text: p });
            }
        }

        return blocks;
    }

    if (parts.length > 0 && QUESTION_TRAIL_RE.test(parts[parts.length - 1])) {
        for (const p of parts.slice(0, -1)) {
            blocks.push({ kind: "paragraph", text: p });
        }
        blocks.push({ kind: "question", text: parts[parts.length - 1] });
        return blocks;
    }

    for (const p of parts) {
        blocks.push({ kind: "paragraph", text: p });
    }

    return blocks;
}