import { useEffect, useState } from "react";
import {
    Link,
    useNavigate,
    useParams,
} from "react-router-dom";

import { useQuiz } from "../contexts/QuizContext";
import { getExam } from "../services/api";
import { ExamTitleEditor } from "../components/quiz/ExamTitleEditor";

import {
    QuestionContent,
} from "../components/quiz/QuestionContent";

import {
    SourceFidelityView,
} from "../components/quiz/SourceFidelityView";

import {
    getParserReview,
    type ParserReview,
    type ParserReviewItem,
} from "../services/parserReview";

import {
    splitQuestionSections,
} from "../utils/questionSections";

import type {
    Exam,
    Question,
} from "../types/types";


const ISSUE_LABELS: Record<string, string> = {
    choice_count_too_low: "Quá ít phương án",
    choice_labels_invalid: "Nhãn phương án không hợp lệ",
    choice_content_empty: "Phương án thiếu nội dung",
    expected_four_choices: "Không đủ phương án A–D theo chỉ dẫn",
    existing_review_flag: "Parser yêu cầu đối chiếu",
};

const UNAVAILABLE_LABELS = {
    missing: "Đề này chưa có báo cáo rà soát khi import.",
    invalid: "Báo cáo rà soát không hợp lệ.",
    unsupported: "Phiên bản báo cáo chưa được hỗ trợ.",
    stale: "Báo cáo không còn khớp danh sách câu hỏi.",
};

const TYPE_LABELS: Record<string, string> = {
    mcp: "Trắc nghiệm",
    true_false_ng: "Đúng / Sai",
    matching: "Nối cặp",
    fill_in: "Trả lời ngắn",
};

type ReviewState =
    | { status: "loading" }
    | { status: "error"; message: string }
    | { status: "loaded"; report: ParserReview };

type AvailableReport = Extract<
    ParserReview,
    { status: "available" }
>;

interface ReviewQuestion {
    question: Question;
    index: number;
    reasons: string[];
}

function getQuestionKey(
    question: Question,
): string {
    return (
        question.question_record_id ||
        String(question.question_id)
    );
}

function missingMedia(question: Question): boolean {
    const content = [
        question.question,
        ...(question.options ?? []).map(
            option => option.content,
        ),
        ...(question.statements ?? []).map(
            statement => statement.content,
        ),
    ].join("\n");

    const references = [
        ...content.matchAll(
            /<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["'][^>]*>|!\[[^\]]*\]\(([^)]+)\)/gi,
        ),
    ];

    return references.some(match =>
        !Object.prototype.hasOwnProperty.call(
            question.inline_images ?? {},
            match[1] ?? match[2],
        ),
    );
}

function getReviewReasons(
    question: Question,
    item?: ParserReviewItem,
): string[] {
    const reasons = new Set<string>();

    if (item?.warning) {
        reasons.add(item.warning);
    }

    for (const code of item?.issue_codes ?? []) {
        reasons.add(ISSUE_LABELS[code] ?? code);
    }

    if (question.requires_review) {
        reasons.add(
            "Nội dung hiện tại cần được rà soát.",
        );
    }

    if (question.response_mode === "review") {
        reasons.add(
            "Cấu trúc câu hỏi cần được đối chiếu.",
        );
    }

    if (question.formula_review?.length) {
        reasons.add(
            "Công thức cần được đối chiếu với PDF gốc.",
        );
    }

    if (
        question.requires_source_image ||
        item?.requires_source_image
    ) {
        reasons.add(
            "Cần kiểm tra định dạng hoặc nội dung trên PDF gốc.",
        );
    }

    if (missingMedia(question)) {
        reasons.add(
            "Có hình ảnh chưa được khôi phục đầy đủ.",
        );
    }

    return [...reasons];
}

function validateImportReport(
    exam: Exam,
    report: ParserReview | null,
): AvailableReport | null {
    if (report?.status !== "available") {
        return null;
    }

    const ids = exam.questions.map(
        question => question.question_record_id,
    );

    if (
        ids.some(id => !id) ||
        new Set(ids).size !== ids.length
    ) {
        return null;
    }

    const summary = report.review_summary;
    const items = report.review_items;

    if (
        summary.total_questions !== exam.questions.length ||
        summary.needs_review !== items.length ||
        !Number.isInteger(summary.structural_issues) ||
        summary.structural_issues < 0 ||
        summary.structural_issues > items.length
    ) {
        return null;
    }

    const validIds = new Set(ids);
    const seen = new Set<string>();

    for (const item of items) {
        if (
            !item ||
            typeof item.question_record_id !== "string" ||
            !validIds.has(item.question_record_id) ||
            seen.has(item.question_record_id) ||
            !Array.isArray(item.issue_codes) ||
            !item.issue_codes.every(
                code => typeof code === "string",
            )
        ) {
            return null;
        }

        seen.add(item.question_record_id);
    }

    return report;
}

function questionTypeLabel(question: Question): string {
    if (question.response_mode === "image_choice") {
        return "Trắc nghiệm hình ảnh";
    }

    if (
        question.response_mode === "true_false" ||
        question.statements?.length
    ) {
        return "Đúng / Sai";
    }

    if (question.response_mode === "review") {
        return "Cần đối chiếu";
    }

    return TYPE_LABELS[question.type] ?? question.type;
}

export function ExamPreviewPage() {
    const { examId } = useParams<{
        examId: string;
    }>();

    if (!examId) {
        return (
            <div role="alert" className="p-6">
                Không tìm thấy mã đề thi.
            </div>
        );
    }

    return (
        <ExamPreview
            key={examId}
            examId={examId}
        />
    );
}

function ExamPreview({
                         examId,
                     }: {
    examId: string;
}) {
    const [exam, setExam] = useState<Exam | null>(null);

    const [error, setError] =
        useState<string | null>(null);

    const [review, setReview] =
        useState<ReviewState>({
            status: "loading",
        });

    const [filter, setFilter] =
        useState<"all" | "review">("all");

    const [reviewRetry, setReviewRetry] = useState(0);
    const [examRetry, setExamRetry] = useState(0);

    const navigate = useNavigate();
    const { resetQuiz } = useQuiz();

    useEffect(() => {
        let cancelled = false;

        getExam(examId)
            .then(result => {
                if (!cancelled) {
                    setExam(result);
                    setError(null);
                }
            })
            .catch((cause: unknown) => {
                if (!cancelled) {
                    setError(
                        cause instanceof Error
                            ? cause.message
                            : "Không thể tải đề thi.",
                    );
                }
            });

        return () => {
            cancelled = true;
        };
    }, [examId, examRetry]);

    useEffect(() => {
        const controller = new AbortController();

        getParserReview(
            examId,
            controller.signal,
        )
            .then(report => {
                if (!controller.signal.aborted) {
                    setReview({
                        status: "loaded",
                        report,
                    });
                }
            })
            .catch((cause: unknown) => {
                if (!controller.signal.aborted) {
                    setReview({
                        status: "error",
                        message:
                            cause instanceof Error
                                ? cause.message
                                : "Không thể tải báo cáo.",
                    });
                }
            });

        return () => {
            controller.abort();
        };
    }, [examId, reviewRetry]);

    function retryExam() {
        setExam(null);
        setError(null);
        setExamRetry(value => value + 1);
    }

    function retryReview() {
        setReview({ status: "loading" });
        setReviewRetry(value => value + 1);
    }

    if (error) {
        return (
            <div
                role="alert"
                className="mx-auto max-w-4xl p-6"
            >
                <p className="text-[var(--color-danger)]">
                    {error}
                </p>

                <button
                    type="button"
                    onClick={retryExam}
                    className="mt-3 text-sm text-[var(--color-primary)] underline"
                >
                    Tải lại đề thi
                </button>
            </div>
        );
    }

    if (!exam) {
        return (
            <div
                role="status"
                className="mx-auto max-w-4xl p-6"
            >
                Đang tải câu hỏi...
            </div>
        );
    }

    const report =
        review.status === "loaded"
            ? review.report
            : null;

    const available = validateImportReport(
        exam,
        report,
    );

    const reviewById = new Map(
        available?.review_items.map(item => [
            item.question_record_id,
            item,
        ]),
    );

    const questions: ReviewQuestion[] =
        exam.questions.map((question, index) => ({
            question,
            index,
            reasons: getReviewReasons(
                question,
                reviewById.get(
                    question.question_record_id ?? "",
                ),
            ),
        }));

    const reviewCount = questions.filter(
        item => item.reasons.length > 0,
    ).length;

    const visible = questions.filter(
        item =>
            filter === "all" ||
            item.reasons.length > 0,
    );

    return (
        <div className="mx-auto max-w-5xl px-6 py-10 text-[var(--color-text)]">

            <header className="mb-6 flex flex-wrap items-center justify-between gap-4">

                <div>
                    <Link
                        to="/history"
                        className="text-sm text-[var(--color-primary)]"
                    >
                        ← Lịch sử PDF
                    </Link>

                    <h1 className="mt-2 text-3xl font-semibold">
                        {exam.title}
                    </h1>

                    <ExamTitleEditor
                        examId={exam.id}
                        name={exam.title}
                        onRenamed={(title) =>
                            setExam((previous) =>
                                previous?.id === exam.id
                                    ? { ...previous, title }
                                    : previous,
                            )
                        }
                    />

                    <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                        {exam.questions.length} câu hỏi đã trích xuất
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => {
                        resetQuiz();
                        navigate(`/quiz/${exam.id}`);
                    }}
                    className="rounded-md bg-[var(--color-primary)] px-5 py-2.5 font-medium text-white"
                >
                    Làm bài
                </button>

            </header>

            {exam.document_context && (
                <section className="mb-6 rounded-lg border border-[var(--color-border)] p-4">
                    <h2 className="font-semibold">
                        Dữ kiện chung của đề
                    </h2>

                    <QuestionContent
                        content={exam.document_context}
                        className="mt-2 text-sm"
                    />
                </section>
            )}

            <section
                className="mb-6 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5"
                aria-label="Báo cáo rà soát câu hỏi"
            >
                <h2 className="text-lg font-semibold">
                    Rà soát đề thi
                </h2>

                <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                    Kết hợp cảnh báo khi import PDF và
                    cảnh báo hiển thị hiện tại.
                    Chưa có cảnh báo không đồng nghĩa
                    với nội dung hoặc đáp án đã được xác nhận.
                </p>

                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <SummaryCard
                        label="Tổng số câu"
                        value={exam.questions.length}
                    />

                    <SummaryCard
                        label="Cần rà soát"
                        value={reviewCount}
                    />

                    <SummaryCard
                        label="Chưa thấy cảnh báo"
                        value={
                            exam.questions.length - reviewCount
                        }
                    />
                </div>

                {review.status === "loading" && (
                    <p role="status" className="mt-3 text-sm">
                        Đang tải báo cáo import...
                        Bộ lọc hiện dựa trên cảnh báo hiển thị.
                    </p>
                )}

                {review.status === "error" && (
                    <div role="alert" className="mt-3 text-sm">
                        <p>
                            {review.message}
                            {" "}
                            Vẫn có thể rà soát nội dung hiện tại.
                        </p>

                        <button
                            type="button"
                            onClick={retryReview}
                            className="mt-2 text-[var(--color-primary)] underline"
                        >
                            Tải lại báo cáo
                        </button>
                    </div>
                )}

                {report?.status === "unavailable" && (
                    <p className="mt-3 text-sm">
                        {UNAVAILABLE_LABELS[report.reason] ??
                            "Chưa có dữ liệu rà soát."}
                        {" "}
                        Không thể kết luận đề không có lỗi.
                    </p>
                )}

                {report?.status === "available" && !available && (
                    <p role="alert" className="mt-3 text-sm">
                        Báo cáo import không hợp lệ hoặc
                        không khớp danh sách câu hỏi.
                        Bộ lọc chỉ sử dụng cảnh báo hiện tại.
                    </p>
                )}

                {available && (
                    <p className="mt-3 text-xs text-[var(--color-text-secondary)]">
                        Báo cáo import ghi nhận{" "}
                        {available.review_summary.needs_review}
                        {" "}câu cần rà soát,
                        trong đó có{" "}
                        {available.review_summary.structural_issues}
                        {" "}câu có lỗi cấu trúc.
                    </p>
                )}

                <div
                    className="mt-4 flex flex-wrap gap-2"
                    aria-label="Lọc câu hỏi"
                >
                    {(["all", "review"] as const).map(value => (
                        <button
                            key={value}
                            type="button"
                            aria-pressed={filter === value}
                            onClick={() => setFilter(value)}
                            className={`rounded-md border border-[var(--color-border)] px-3 py-2 text-sm ${
                                filter === value
                                    ? "bg-[var(--color-primary)] text-white"
                                    : ""
                            }`}
                        >
                            {value === "all"
                                ? `Tất cả (${questions.length})`
                                : `Cần rà soát (${reviewCount})`}
                        </button>
                    ))}
                </div>

            </section>

            <div className="space-y-5">
                {visible.length === 0 && (
                    <p className="rounded-lg border border-[var(--color-border)] p-4 text-sm">
                        Không có câu hỏi trong bộ lọc hiện tại.
                    </p>
                )}

                {visible.map(item => (
                    <ReviewQuestionCard
                        key={getQuestionKey(item.question)}
                        item={item}
                    />
                ))}
            </div>

        </div>
    );
}

function SummaryCard({
                         label,
                         value,
                     }: {
    label: string;
    value: number;
}) {
    return (
        <div className="rounded-lg border border-[var(--color-border)] p-3">
            <p className="text-sm text-[var(--color-text-secondary)]">
                {label}
            </p>

            <p className="mt-1 text-2xl font-semibold">
                {value}
            </p>
        </div>
    );
}

function ReviewQuestionCard({
                                item,
                            }: {
    item: ReviewQuestion;
}) {
    const { question, index, reasons } = item;

    const { instruction, body } = splitQuestionSections(
        question.question,
    );

    const hasStatements = Boolean(
        question.statements?.length,
    );

    return (
        <article className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5">

            {instruction && (
                <section
                    aria-label="Hướng dẫn làm bài"
                    className="mb-5 border-b border-[var(--color-border)] pb-5"
                >
                    <h3 className="mb-2 text-sm font-semibold">
                        Hướng dẫn làm bài
                    </h3>

                    <QuestionContent
                        content={instruction}
                        inlineImages={question.inline_images}
                        className="text-sm text-[var(--color-text-secondary)]"
                    />
                </section>
            )}

            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                    <h2 className="text-lg font-semibold">
                        Câu {index + 1}
                    </h2>

                    <p className="text-xs text-[var(--color-text-secondary)]">
                        {questionTypeLabel(question)}
                        {question.page_number != null &&
                            ` · Trang ${question.page_number}`}
                    </p>
                </div>

                {reasons.length > 0 && (
                    <span className="rounded-md border border-amber-500 px-2 py-1 text-xs font-medium">
                        Cần rà soát
                    </span>
                )}
            </div>

            {reasons.length > 0 && (
                <div className="mb-4 rounded-md border border-amber-500 p-3 text-sm">
                    <ul className="list-disc space-y-1 pl-5">
                        {reasons.map(reason => (
                            <li key={reason}>
                                {reason}
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <QuestionContent
                content={body}
                inlineImages={question.inline_images}
                className="text-[var(--color-text)]"
            />

            {question.statements?.map(statement => (
                <div
                    key={statement.label}
                    className="mt-3 flex gap-2 border-b border-[var(--color-border)] pb-2"
                >
                    <strong>{statement.label})</strong>

                    <QuestionContent
                        content={statement.content}
                        inlineImages={question.inline_images}
                    />
                </div>
            ))}

            {!hasStatements &&
                Boolean(question.options?.length) && (
                    <ol className="mt-4 space-y-2">
                        {question.options?.map((option, index) => (
                            <li
                                key={`${option.label}-${index}`}
                                className="flex gap-2 text-sm"
                            >
                                <strong>{option.label}.</strong>

                                <QuestionContent
                                    content={option.content}
                                    inlineImages={question.inline_images}
                                />
                            </li>
                        ))}
                    </ol>
                )}

            {question.type === "matching" &&
                Boolean(question.matches?.length) && (
                    <div className="mt-4 grid gap-4 sm:grid-cols-2">

                        <div className="space-y-2">
                            <h3 className="text-sm font-semibold">
                                Nội dung cần nối
                            </h3>

                            {question.matches?.map(
                                (match, index) => (
                                    <div
                                        key={index}
                                        className="flex gap-2 text-sm"
                                    >
                                        <strong>{index + 1}.</strong>

                                        <QuestionContent
                                            content={match.description}
                                            inlineImages={question.inline_images}
                                        />
                                    </div>
                                ),
                            )}
                        </div>

                        <div className="space-y-2">
                            <h3 className="text-sm font-semibold">
                                Phương án
                            </h3>

                            {[...new Set(
                                question.matches?.map(
                                    match => match.answer,
                                ) ?? [],
                            )].sort().map((answer, index) => (
                                <QuestionContent
                                    key={index}
                                    content={answer}
                                    inlineImages={question.inline_images}
                                    className="text-sm"
                                />
                            ))}
                        </div>

                    </div>
                )}

            <div className="mt-4">
                <SourceFidelityView
                    question={{
                        ...question,
                        requires_source_image:
                            question.requires_source_image ||
                            reasons.length > 0,
                    }}
                />
            </div>

        </article>
    );
}
