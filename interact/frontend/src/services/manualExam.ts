import { requireSupabase } from "./supabase";

import type {
    Exam,
    Question,
    QuestionType,
} from "../types/types";

export interface ManualOption {
    content: string;
    correct: boolean;
}

export interface ManualMatch {
    description: string;
    answer: string;
}

export interface ManualQuestion {
    id: string;
    section: number;
    body: string;
    type: QuestionType;
    multipleChoice: boolean;
    options: ManualOption[];
    shortAnswers: string;
    trueFalseAnswer: string;
    matches: ManualMatch[];
    explanation: string;
    needsReview: boolean;
    confirmed: boolean;
    source?: Question;
}

const MEDIA_PATTERN =
    /<img\b|!\[[^\]]*\]\(|\\includegraphics\b/i;

const FORMAT_DEPENDENT =
    /\bunderlined\b|\bgạch\s+chân\b/iu;

export function blankOptions(): ManualOption[] {
    return Array.from(
        { length: 4 },
        () => ({
            content: "",
            correct: false,
        }),
    );
}

export function newManualQuestion(
    section = 1,
): ManualQuestion {
    return {
        id: crypto.randomUUID(),
        section,
        body: "",
        type: "mcp",
        multipleChoice: false,
        options: blankOptions(),
        shortAnswers: "",
        trueFalseAnswer: "",
        matches: [],
        explanation: "",
        needsReview: false,
        confirmed: true,
    };
}

export function createManualQuestions(
    exam: Exam,
): ManualQuestion[] {
    return exam.questions.map((question) => {
        const groupedStatements =
            question.response_mode === "true_false" ||
            Boolean(question.statements?.length);

        const content = [
            question.question,
            ...(question.options ?? []).map(
                (option) => option.content,
            ),
            ...(question.statements ?? []).map(
                (statement) => statement.content,
            ),
            ...(question.matches ?? []).flatMap(
                (match) => [
                    match.description,
                    match.answer,
                ],
            ),
            question.explanation ?? "",
        ].join("\n");

        const needsReview = Boolean(
            groupedStatements ||
            question.requires_review ||
            question.requires_source_image ||
            question.formula_review?.length ||
            question.response_mode === "review" ||
            question.response_mode === "image_choice" ||
            Object.keys(
                question.inline_images ?? {},
            ).length ||
            MEDIA_PATTERN.test(content) ||
            FORMAT_DEPENDENT.test(content),
        );

        const correctLabels = new Set(
            question.user_confirmed_answer
                ? [question.user_confirmed_answer]
                : question.option_answer ?? [],
        );

        const body = groupedStatements
            ? [
                question.question,
                "",
                ...(question.statements ?? []).map(
                    (statement) =>
                        `${statement.label}) ${statement.content}`,
                ),
            ].join("\n")
            : question.question;

        const options =
            (question.options ?? []).map(
                (option) => ({
                    content: option.content,
                    correct:
                        !needsReview &&
                        correctLabels.has(option.label),
                }),
            );

        return {
            ...newManualQuestion(
                question.section_index ?? 1,
            ),

            body,

            type: groupedStatements
                ? "mcp"
                : question.type,

            multipleChoice:
            question.multiple_choice,

            options: options.length
                ? options
                : blankOptions(),

            shortAnswers: needsReview
                ? ""
                : (question.fill_in_answers ?? [])
                    .join("\n"),

            trueFalseAnswer: needsReview
                ? ""
                : question.option_answer?.[0] ?? "",

            matches:
                (question.matches ?? []).map(
                    (match) => ({
                        description: match.description,
                        answer: match.answer,
                    }),
                ),

            explanation:
                question.explanation ?? "",

            needsReview,
            confirmed: !needsReview,
            source: question,
        };
    });
}

export function orderManualQuestions(
    questions: ManualQuestion[],
): ManualQuestion[] {
    return [...questions].sort(
        (left, right) =>
            left.section - right.section,
    );
}

export function numberManualQuestions(
    questions: ManualQuestion[],
) {
    const counters = new Map<number, number>();

    return orderManualQuestions(questions).map(
        (question) => {
            const number =
                (counters.get(question.section) ?? 0) + 1;

            counters.set(
                question.section,
                number,
            );

            return {
                question,
                number,
                label:
                    `Phần ${question.section} – Câu ${number}`,
            };
        },
    );
}

export function clearManualAnswers(
    question: ManualQuestion,
): ManualQuestion {
    return {
        ...question,

        options: question.options.map(
            (option) => ({
                ...option,
                correct: false,
            }),
        ),

        shortAnswers: "",
        trueFalseAnswer: "",
        matches: question.matches.map(
            (match) => ({
                ...match,
                answer: "",
            }),
        ),

        explanation: "",
    };
}

export function splitManualQuestion(
    question: ManualQuestion,
    position: number,
): [ManualQuestion, ManualQuestion] {
    if (
        !Number.isInteger(position) ||
        position <= 0 ||
        position >= question.body.length
    ) {
        throw new Error(
            "Đặt con trỏ tại vị trí cần tách trong nội dung.",
        );
    }

    const left =
        question.body.slice(0, position).trim();

    const right =
        question.body.slice(position).trim();

    if (!left || !right) {
        throw new Error(
            "Hai câu sau khi tách phải có nội dung.",
        );
    }

    const first: ManualQuestion = {
        ...clearManualAnswers(question),
        body: left,
        confirmed: !question.needsReview,
    };

    const second: ManualQuestion = {
        ...newManualQuestion(question.section),
        body: right,
        source: question.source,
        needsReview: question.needsReview,
        confirmed: !question.needsReview,
    };

    return [first, second];
}

function questionAsText(
    question: ManualQuestion,
): string {
    const lines = [question.body];

    if (question.type === "mcp") {
        question.options.forEach(
            (option, index) => {
                if (option.content.trim()) {
                    lines.push(
                        `${String.fromCharCode(65 + index)}. ${option.content}`,
                    );
                }
            },
        );
    }

    if (question.type === "matching") {
        question.matches.forEach((match) => {
            if (match.description.trim()) {
                lines.push(match.description);
            }
        });

        lines.push(
            ...question.matches
                .map((match) => match.answer)
                .filter(Boolean),
        );
    }

    return lines.join("\n");
}

export function mergeManualQuestions(
    first: ManualQuestion,
    second: ManualQuestion,
): ManualQuestion {
    if (first.section !== second.section) {
        throw new Error(
            "Chỉ gộp các câu trong cùng một phần.",
        );
    }

    return {
        ...newManualQuestion(first.section),
        id: first.id,

        body: [
            questionAsText(first),
            "",
            questionAsText(second),
        ].join("\n"),

        source: first.source,
        needsReview: true,
        confirmed: false,
    };
}

export function splitGroupedStatements(
    question: ManualQuestion,
): ManualQuestion[] {
    const source = question.source;

    if (!source?.statements?.length) {
        throw new Error(
            "Câu hỏi không có danh sách mệnh đề.",
        );
    }

    return source.statements.map(
        (statement, index) => ({
            ...newManualQuestion(question.section),

            id: index === 0
                ? question.id
                : crypto.randomUUID(),

            body: [
                source.question,
                "",
                `${statement.label}) ${statement.content}`,
            ].join("\n"),

            options: [
                {
                    content: "Đúng",
                    correct:
                        statement.correct_answer === true,
                },
                {
                    content: "Sai",
                    correct:
                        statement.correct_answer === false,
                },
            ],

            source,
            needsReview: true,
            confirmed: false,
        }),
    );
}

function blocks(value: string) {
    if (!value.trim()) return [];

    return [
        {
            type: "text",
            value: value.trim(),
        },
    ];
}

function assertTextOnly(
    content: string,
    label: string,
) {
    if (MEDIA_PATTERN.test(content)) {
        throw new Error(
            `${label} vẫn chứa tham chiếu hình ảnh. ` +
            "Hãy chuyển thành nội dung văn bản đầy đủ " +
            "hoặc loại câu khỏi bản chỉnh sửa.",
        );
    }
}

export function validateManualExam(
    title: string,
    context: string,
    questions: ManualQuestion[],
): string[] {
    const errors: string[] = [];

    if (!title.trim() || title.trim().length > 120) {
        errors.push(
            "Tên đề phải có từ 1 đến 120 ký tự.",
        );
    }

    if (!questions.length || questions.length > 500) {
        errors.push(
            "Đề phải có từ 1 đến 500 câu hỏi.",
        );
    }

    if (MEDIA_PATTERN.test(context)) {
        errors.push(
            "Dữ kiện chung chứa ảnh chưa được chuyển đổi.",
        );
    }

    for (const {
        question,
        label,
    } of numberManualQuestions(questions)) {
        if (
            !Number.isInteger(question.section) ||
            question.section < 1 ||
            question.section > 100
        ) {
            errors.push(
                `${label}: số phần không hợp lệ.`,
            );
        }

        if (!question.body.trim()) {
            errors.push(
                `${label}: chưa nhập nội dung.`,
            );
        }

        if (
            question.needsReview &&
            !question.confirmed
        ) {
            errors.push(
                `${label}: chưa xác nhận đã rà soát.`,
            );
        }

        const texts = [
            question.body,
            question.explanation,

            ...(question.type === "mcp"
                ? question.options.map(
                    (option) => option.content,
                )
                : []),

            ...(question.type === "fill_in"
                ? [question.shortAnswers]
                : []),

            ...(question.type === "matching"
                ? question.matches.flatMap(
                    (match) => [
                        match.description,
                        match.answer,
                    ],
                )
                : []),
        ];

        for (const text of texts) {
            try {
                assertTextOnly(text, label);
            } catch (error) {
                errors.push(
                    error instanceof Error
                        ? error.message
                        : `${label}: nội dung không hợp lệ.`,
                );

                break;
            }
        }

        if (question.type === "mcp") {
            const options = question.options;

            if (
                options.length < 2 ||
                options.length > 12
            ) {
                errors.push(
                    `${label}: cần từ 2 đến 12 phương án.`,
                );
            }

            if (
                options.some(
                    (option) =>
                        !option.content.trim(),
                )
            ) {
                errors.push(
                    `${label}: có phương án chưa nhập.`,
                );
            }

            const normalized = options.map(
                (option) =>
                    option.content.trim().toLowerCase(),
            );

            if (
                new Set(normalized).size !==
                normalized.length
            ) {
                errors.push(
                    `${label}: có phương án trùng nhau.`,
                );
            }

            if (
                !question.multipleChoice &&
                options.filter(
                    (option) => option.correct,
                ).length > 1
            ) {
                errors.push(
                    `${label}: chỉ được có một đáp án đúng.`,
                );
            }
        }

        if (
            question.type === "true_false_ng" &&
            !["", "true", "false", "ng"].includes(
                question.trueFalseAnswer,
            )
        ) {
            errors.push(
                `${label}: đáp án đúng/sai không hợp lệ.`,
            );
        }

        if (question.type === "matching") {
            if (
                !question.matches.some(
                    (match) =>
                        match.description.trim(),
                ) ||
                question.matches.some(
                    (match) =>
                        !match.answer.trim(),
                )
            ) {
                errors.push(
                    `${label}: cần nhập đầy đủ các cặp nối.`,
                );
            }
        }
    }

    return errors;
}

export function buildManualExamBundle(
    original: Exam,
    ownerId: string,
    title: string,
    context: string,
    questions: ManualQuestion[],
) {
    const errors = validateManualExam(
        title,
        context,
        questions,
    );

    if (errors.length) {
        throw new Error(errors[0]);
    }

    const examId =
        `manual-${crypto.randomUUID()}`;

    const requestId =
        crypto.randomUUID();

    const rows = numberManualQuestions(questions);

    const questionPayload = rows.map(
        ({ question, number }, index) => {
            const questionId =
                crypto.randomUUID();

            const mcpOptions =
                question.type === "mcp"
                    ? question.options.map(
                        (option, optionIndex) => ({
                            id: crypto.randomUUID(),
                            label: String.fromCharCode(
                                65 + optionIndex,
                            ),
                            content: blocks(
                                option.content,
                            ),
                            is_correct: option.correct,
                            order_index: optionIndex,
                        }),
                    )
                    : question.type === "true_false_ng"
                        ? [
                            ["true", "Đúng"],
                            ["false", "Sai"],
                            ["ng", "Không có thông tin"],
                        ].map(
                            ([label, content], optionIndex) => ({
                                id: crypto.randomUUID(),
                                label,
                                content: blocks(content),
                                is_correct:
                                    label === question.trueFalseAnswer,
                                order_index: optionIndex,
                            }),
                        )
                        : [];

            const fillAnswers =
                question.type === "fill_in"
                    ? [
                        ...new Set(
                            question.shortAnswers
                                .split(/\r?\n/)
                                .map(
                                    (answer) => answer.trim(),
                                )
                                .filter(Boolean),
                        ),
                    ].map(
                        (answer, answerIndex) => ({
                            id: crypto.randomUUID(),
                            content: blocks(answer),
                            order_index: answerIndex,
                        }),
                    )
                    : [];

            const matchPairs =
                question.type === "matching"
                    ? question.matches.map(
                        (match, matchIndex) => ({
                            id: crypto.randomUUID(),

                            description_content:
                                match.description.trim()
                                    ? blocks(match.description)
                                    : null,

                            answer_content:
                                blocks(match.answer),

                            is_distractor:
                                !match.description.trim(),

                            order_index: matchIndex,
                        }),
                    )
                    : [];

            return {
                id: questionId,

                composite_id:
                    `${examId}_S${String(question.section).padStart(2, "0")}` +
                    `_Q${String(number).padStart(2, "0")}`,

                // Unique global identity for the quiz engine.
                question_id: index + 1,

                // Original numbering within the manual section.
                source_question_number: number,

                type: question.type,

                multiple_choice:
                    question.type === "mcp" &&
                    question.multipleChoice,

                question_content: blocks(
                    question.body,
                ),

                explanation_content: blocks(
                    question.explanation,
                ),

                page_number: null,

                mcp_options: mcpOptions,

                fill_in_answers: fillAnswers,

                match_pairs: matchPairs,
            };
        },
    );

    return {
        ownerId,

        exam: {
            id: examId,

            name: title.trim(),

            subject: original.subject_id || "uploaded",

            author: "Manual editor",

            source_file:
                original.source_file ?? null,

            // Do not attach old crop geometry to edited questions.
            source_path: null,

            extra: {
                origin: "manual",

                document_context_v1: context.trim(),

                manual_v1: {
                    request_id: requestId,

                    parent_exam_id: original.id,

                    parent_exam_title: original.title,

                    question_count: questionPayload.length,

                    source_questions: rows.map(
                        ({ question }, index) => ({
                            question_id: index + 1,

                            source_question_id:
                                question.source?.question_id ??
                                null,
                        }),
                    ),
                },
            },
        },

        questions: questionPayload,
    };
}

export type ManualExamBundle =
    ReturnType<typeof buildManualExamBundle>;

export async function saveManualExam(
    bundle: ManualExamBundle,
): Promise<string> {
    const supabase = requireSupabase();

    const {
        data: { session },
        error: sessionError,
    } = await supabase.auth.getSession();

    if (
        sessionError ||
        !session ||
        session.user.id !== bundle.ownerId
    ) {
        throw new Error(
            "Phiên đăng nhập đã thay đổi. Vui lòng đăng nhập lại.",
        );
    }

    let failure: unknown;

    try {
        const { data, error } = await supabase.rpc(
            "quizpdf_create_exam_bundle",
            {
                p_exam: bundle.exam,
                p_questions: bundle.questions,
            },
        );

        if (error) {
            throw new Error(error.message);
        }

        if (
            data?.exam_id !== bundle.exam.id ||
            data?.question_count !==
            bundle.questions.length
        ) {
            throw new Error(
                "Kết quả lưu đề không hợp lệ.",
            );
        }

        return bundle.exam.id;
    } catch (error) {
        failure = error;
    }

    // An interrupted response may occur after a successful commit.
    // Retry with the same exam ID instead of creating duplicates.
    try {
        const { data, error } = await supabase
            .from("exams")
            .select("id,extra,questions(count)")
            .eq("id", bundle.exam.id)
            .eq("owner_id", bundle.ownerId)
            .maybeSingle();

        const storedCount = Array.isArray(
            data?.questions,
        )
            ? data.questions[0]?.count
            : undefined;

        if (
            !error &&
            data?.id === bundle.exam.id &&
            data.extra?.manual_v1?.request_id ===
            bundle.exam.extra.manual_v1.request_id &&
            storedCount === bundle.questions.length
        ) {
            return bundle.exam.id;
        }
    } catch {
        // Retain the original error for the caller.
    }

    throw new Error(
        "Chưa thể xác nhận việc lưu bản chỉnh sửa. " +
        "Hãy thử lưu lại cùng bản đề.",
        {
            cause: failure,
        },
    );
}