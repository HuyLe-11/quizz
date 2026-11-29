import { requireSupabase } from "./supabase";

import type {
    SyllabusDocument,
    SyllabusQuestionGenerationResult,
} from "./api";

interface TextBlock {
    type: "text";
    value: string;
}

interface ExamOption {
    id: string;
    label: string;
    content: TextBlock[];
    is_correct: boolean;
    order_index: number;
}

interface ExamQuestion {
    id: string;
    composite_id: string;
    question_id: number;
    source_question_number: number;
    type: "mcp";
    multiple_choice: false;
    question_content: TextBlock[];
    explanation_content: TextBlock[];
    page_number: null;
    mcp_options: ExamOption[];
}

interface RagQuestionMetadata {
    question_id: number;
    difficulty: "easy" | "medium" | "hard";
    grounding_type: "source_supported" | "syllabus_aligned";
    source_references: {
        chunk_id: string;
        source_pages: number[];
    }[];
}

interface RagMetadata {
    request_id: string;
    document_id: string;
    document_title: string;
    source_file: string;
    topic: string;
    questions: RagQuestionMetadata[];
}

interface ExamPayload {
    id: string;
    name: string;
    subject: string;
    author: string;
    source_file: string | null;
    source_path: null;
    extra: {
        origin: "rag";
        rag_v1: RagMetadata;
    };
}

export interface AiExamDraft {
    ownerId: string;
    exam: ExamPayload;
    questions: ExamQuestion[];
}

export interface SavedAiExam {
    exam_id: string;
    question_count: number;
}

export function isAiExamId(examId: string): boolean {
    return examId.startsWith("ai-");
}

function textBlock(value: string): TextBlock[] {
    return [
        {
            type: "text",
            value,
        },
    ];
}

function truncateText(value: string, limit: number): string {
    return Array.from(value).slice(0, limit).join("");
}

function difficultyLabel(
    difficulty: RagQuestionMetadata["difficulty"],
): string {
    switch (difficulty) {
        case "easy":
            return "Dễ";

        case "medium":
            return "Trung bình";

        case "hard":
            return "Khó";
    }
}

export async function getAiExamOwner(): Promise<string> {
    const supabase = requireSupabase();

    const {
        data: { session },
        error,
    } = await supabase.auth.getSession();

    if (error || !session) {
        throw new Error(
            "Phiên đăng nhập không hợp lệ. Vui lòng đăng nhập lại.",
        );
    }

    return session.user.id;
}

export function createAiExamDraft(
    result: SyllabusQuestionGenerationResult,
    syllabus: SyllabusDocument,
    ownerId: string,
): AiExamDraft {
    if (
        result.status !== "generated" ||
        !Array.isArray(result.questions) ||
        result.questions.length < 1 ||
        result.questions.length > 10
    ) {
        throw new Error(
            "Không có bộ câu hỏi AI hợp lệ để lưu.",
        );
    }

    if (
        result.document_id !== syllabus.document_id
    ) {
        throw new Error(
            "Thông tin đề cương không khớp với kết quả AI.",
        );
    }

    const examId = `ai-${crypto.randomUUID()}`;
    const requestId = crypto.randomUUID();

    const questionMetadata: RagQuestionMetadata[] = [];

    const questions: ExamQuestion[] =
        result.questions.map((question, index) => {
            const number = index + 1;

            if (
                typeof question.question !== "string" ||
                !question.question.trim()
            ) {
                throw new Error(
                    `Câu ${number} không có nội dung hợp lệ.`,
                );
            }

            if (
                !Array.isArray(question.options) ||
                question.options.length !== 4
            ) {
                throw new Error(
                    `Câu ${number} không có đủ bốn phương án.`,
                );
            }

            const correctIndex =
                question.correct_answer_index;

            if (
                !Number.isInteger(correctIndex) ||
                correctIndex < 0 ||
                correctIndex >= question.options.length
            ) {
                throw new Error(
                    `Đáp án câu ${number} không hợp lệ.`,
                );
            }

            const labels = question.options.map(
                (option) => option.label,
            );

            if (
                labels.some(
                    (label, optionIndex) =>
                        label !== String.fromCharCode(65 + optionIndex),
                ) ||
                new Set(labels).size !== labels.length
            ) {
                throw new Error(
                    `Nhãn phương án của câu ${number} không hợp lệ.`,
                );
            }

            if (
                question.correct_answer !==
                labels[correctIndex]
            ) {
                throw new Error(
                    `Thông tin đáp án câu ${number} không nhất quán.`,
                );
            }

            const recordId = crypto.randomUUID();

            const options: ExamOption[] =
                question.options.map(
                    (option, optionIndex) => {
                        if (
                            typeof option.content !== "string" ||
                            !option.content.trim()
                        ) {
                            throw new Error(
                                `Phương án của câu ${number} bị thiếu nội dung.`,
                            );
                        }

                        return {
                            id: crypto.randomUUID(),
                            label: option.label,
                            content: textBlock(option.content),
                            is_correct:
                                optionIndex === correctIndex,
                            order_index: optionIndex,
                        };
                    },
                );

            if (
                !["easy", "medium", "hard"].includes(
                    question.difficulty,
                )
            ) {
                throw new Error(
                    `Độ khó câu ${number} không hợp lệ.`,
                );
            }

            if (
                question.grounding_type !== "source_supported" &&
                question.grounding_type !== "syllabus_aligned"
            ) {
                throw new Error(
                    `Thông tin grounding của câu ${number} không hợp lệ.`,
                );
            }

            if (
                typeof question.explanation !== "string" ||
                !question.explanation.trim()
            ) {
                throw new Error(
                    `Câu ${number} chưa có giải thích đáp án.`,
                );
            }

            if (
                !Array.isArray(question.source_references) ||
                !question.source_references.length
            ) {
                throw new Error(
                    `Câu ${number} chưa có nguồn tham chiếu.`,
                );
            }

            const references =
                question.source_references.map((reference) => {
                    if (
                        typeof reference.chunk_id !== "string" ||
                        !reference.chunk_id ||
                        !Array.isArray(reference.source_pages) ||
                        !reference.source_pages.length ||
                        reference.source_pages.some(
                            (page) =>
                                !Number.isInteger(page) ||
                                page < 1,
                        )
                    ) {
                        throw new Error(
                            `Nguồn tham chiếu câu ${number} không hợp lệ.`,
                        );
                    }

                    return {
                        chunk_id: reference.chunk_id,
                        source_pages: [
                            ...reference.source_pages,
                        ],
                    };
                });

            const sourcePages = [
                ...new Set(
                    references.flatMap(
                        (reference) =>
                            reference.source_pages,
                    ),
                ),
            ].sort((left, right) => left - right);

            const grounding =
                question.grounding_type === "source_supported"
                    ? "Đáp án được nội dung đề cương hỗ trợ trực tiếp."
                    : "Chủ đề thuộc đề cương; câu trả lời sử dụng thêm kiến thức học thuật.";

            const explanation = [
                question.explanation.trim(),
                "",
                `Độ khó: ${difficultyLabel(question.difficulty)}`,
                `Nguồn: ${result.document_title}`,
                `Trang tham chiếu: ${sourcePages.join(", ")}`,
                `Mức độ grounding: ${grounding}`,
                "",
                "Câu hỏi và giải thích được sinh bởi AI, có thể cần đối chiếu lại với tài liệu.",
            ].join("\n");

            questionMetadata.push({
                question_id: number,
                difficulty: question.difficulty,
                grounding_type: question.grounding_type,
                source_references: references,
            });

            return {
                id: recordId,
                composite_id:
                    `${examId}_Q${String(number).padStart(2, "0")}`,
                question_id: number,
                source_question_number: number,
                type: "mcp",
                multiple_choice: false,
                question_content: textBlock(
                    question.question,
                ),
                explanation_content: textBlock(
                    explanation,
                ),
                page_number: null,
                mcp_options: options,
            };
        });

    const topic = result.topic.trim();

    return {
        ownerId,
        exam: {
            id: examId,
            name: truncateText(
                `AI Practice — ${topic || syllabus.title}`,
                120,
            ),
            subject: syllabus.subject?.trim() || "AI Practice",
            author: "Gemini",
            source_file: syllabus.source_file || null,

            // The syllabus is a reference document, not an exam PDF.
            source_path: null,

            extra: {
                origin: "rag",
                rag_v1: {
                    request_id: requestId,
                    document_id: syllabus.document_id,
                    document_title: result.document_title,
                    source_file: syllabus.source_file,
                    topic,
                    questions: questionMetadata,
                },
            },
        },
        questions,
    };
}

async function recoverSavedExam(
    draft: AiExamDraft,
): Promise<SavedAiExam | null> {
    const supabase = requireSupabase();

    const { data, error } = await supabase
        .from("exams")
        .select("id,extra,questions(count)")
        .eq("id", draft.exam.id)
        .eq("owner_id", draft.ownerId)
        .maybeSingle();

    if (error || !data) {
        return null;
    }

    const requestId =
        data.extra?.rag_v1?.request_id;

    const questionCount =
        Array.isArray(data.questions)
            ? data.questions[0]?.count
            : undefined;

    if (
        data.id !== draft.exam.id ||
        requestId !== draft.exam.extra.rag_v1.request_id ||
        questionCount !== draft.questions.length
    ) {
        return null;
    }

    return {
        exam_id: draft.exam.id,
        question_count: draft.questions.length,
    };
}

export async function saveAiExam(
    draft: AiExamDraft,
): Promise<SavedAiExam> {
    const currentOwner = await getAiExamOwner();

    if (currentOwner !== draft.ownerId) {
        throw new Error(
            "Tài khoản đã thay đổi. Không thể lưu bộ câu hỏi của phiên trước.",
        );
    }

    if (
        !isAiExamId(draft.exam.id) ||
        draft.questions.length < 1 ||
        draft.questions.length > 10
    ) {
        throw new Error(
            "Dữ liệu đề thi AI không hợp lệ.",
        );
    }

    const supabase = requireSupabase();

    let failure: unknown;

    try {
        const { data, error } = await supabase.rpc(
            "quizpdf_create_exam_bundle",
            {
                p_exam: draft.exam,
                p_questions: draft.questions,
            },
        );

        if (error) {
            throw new Error(error.message);
        }

        if (
            data?.exam_id !== draft.exam.id ||
            data?.question_count !==
            draft.questions.length
        ) {
            throw new Error(
                "Máy chủ trả về kết quả lưu đề không hợp lệ.",
            );
        }

        return {
            exam_id: data.exam_id,
            question_count: data.question_count,
        };
    } catch (error) {
        failure = error;
    }

    // Recover an ambiguous result without generating another exam ID.
    // The existing RPC persists the entire bundle atomically.
    try {
        const recovered = await recoverSavedExam(draft);

        if (recovered) {
            return recovered;
        }
    } catch {
        // Preserve the original persistence error.
    }

    throw new Error(
        "Không thể xác nhận việc lưu đề AI. " +
        "Bạn có thể thử lưu lại bộ câu hỏi hiện tại.",
        {
            cause: failure,
        },
    );
}