import { useQuiz } from "../../contexts/QuizContext";

import { QuestionContent } from "./QuestionContent";
import { ExplanationBox } from "./ExplanationBox";
import { McpQuestion } from "./McpQuestion";
import { TrueFalseQuestion } from "./TrueFalseQuestion";
import { StatementQuestion } from "./StatementQuestion";
import { MatchingQuestion } from "./MatchingQuestion";
import { FillInQuestion } from "./FillInQuestion";
import { QuestionTools } from "./QuestionTools";
import { SourceFidelityView } from "./SourceFidelityView";

import {
    canGradeQuestion,
    checkQuestionCorrectness,
} from "../../services/stats";

import {
    canCheckAnswer,
} from "../../utils/quizSession";

import {
    isAiExamId,
} from "../../services/aiExam";

import type {
    Question,
} from "../../types/types";

interface QuestionCardProps {
    question: Question;
    questionIndex: number;
}

export function QuestionCard({
                                 question,
                                 questionIndex,
                             }: QuestionCardProps) {
    const { state, checkAnswer } = useQuiz();

    const revealed =
        state.is_submitted ||
        Boolean(
            state.checked_questions[
                question.question_id
                ],
        );

    const answer =
        state.answers[question.question_id];

    const aiGenerated =
        isAiExamId(state.exam?.id ?? "");

    const getBadgeStyle = (type: string) => {
        switch (type) {
            case "mcp":
                return "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400 border-indigo-200 dark:border-indigo-800";

            case "true_false_ng":
                return "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800";

            case "matching":
                return "bg-cyan-100 text-cyan-700 dark:bg-cyan-900/30 dark:text-cyan-400 border-cyan-200 dark:border-cyan-800";

            case "fill_in":
                return "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 border-amber-200 dark:border-amber-800";

            default:
                return "bg-[var(--color-bg-tertiary)] text-[var(--color-text-secondary)] border-[var(--color-border)]";
        }
    };

    const formatTypeLabel = (type: string) => {
        switch (type) {
            case "mcp":
                return "Trắc nghiệm";

            case "true_false_ng":
                return "Đúng / Sai / Không có thông tin";

            case "matching":
                return "Nối đáp án";

            case "fill_in":
                return "Điền vào chỗ trống";

            default:
                return type;
        }
    };

    const renderQuestionInput = () => {
        if (
            question.response_mode === "true_false"
        ) {
            return (
                <StatementQuestion question={question} />
            );
        }

        if (
            question.response_mode === "review"
        ) {
            return (
                <div className="space-y-3">
                    <p role="alert">
                        Câu hỏi cần đối chiếu PDF,
                        chưa thể làm bài tự động.
                    </p>

                    {question.options?.map((option) => (
                        <div key={option.label}>
                            <strong>
                                {option.label}.{" "}
                            </strong>

                            <QuestionContent
                                content={option.content}
                                inlineImages={
                                    question.inline_images
                                }
                            />
                        </div>
                    ))}
                </div>
            );
        }

        switch (question.type) {
            case "mcp":
                return (
                    <McpQuestion question={question} />
                );

            case "true_false_ng":
                return (
                    <TrueFalseQuestion question={question} />
                );

            case "matching":
                return (
                    <MatchingQuestion question={question} />
                );

            case "fill_in":
                return (
                    <FillInQuestion question={question} />
                );

            default:
                return (
                    <div className="text-red-500">
                        Dạng câu hỏi chưa được hỗ trợ
                    </div>
                );
        }
    };

    return (
        <div className="w-full bg-[var(--color-surface)] border border-[var(--color-border)] rounded-2xl p-6 md:p-8 shadow-sm animate-fade-in-up">

            <div className="flex flex-wrap items-center gap-3 mb-6">

                <span className="font-mono text-sm font-bold text-[var(--color-text-muted)]">
                    {question.section_label
                        ? `${question.section_label} · Câu ${
                            question.pdf_question_number ??
                            question.question_id
                        }`
                        : `Câu ${
                            question.pdf_question_number ??
                            question.session_source_index ??
                            questionIndex + 1
                        }`}
                </span>

                <span
                    className={`px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider border ${getBadgeStyle(question.type)}`}
                >
                    {question.response_mode === "true_false"
                        ? "Đúng / Sai từng mệnh đề"
                        : question.response_mode === "review"
                            ? "Cần rà soát"
                            : formatTypeLabel(question.type)}
                </span>

                {aiGenerated && (
                    <span className="rounded-full border border-[var(--color-primary)] bg-[var(--color-primary-light)] px-2.5 py-0.5 text-xs font-semibold text-[var(--color-primary)]">
                        AI Generated
                    </span>
                )}

                {!question.response_mode &&
                    question.type === "mcp" &&
                    question.multiple_choice && (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-[var(--color-bg-secondary)] text-[var(--color-text-secondary)] border border-[var(--color-border)]">
                            Chọn nhiều đáp án
                        </span>
                    )}
            </div>

            <div className="mb-8">
                <QuestionContent
                    content={question.question}
                    inlineImages={question.inline_images}
                    className="text-lg md:text-xl font-medium"
                />
            </div>

            {!aiGenerated && (
                <SourceFidelityView question={question} />
            )}

            <div className="mb-4">
                {revealed &&
                    !canGradeQuestion(question) && (
                        <p className="mb-3 text-sm text-[var(--color-text-muted)]">
                            Chưa có đáp án xác minh;
                            câu này không tính điểm.
                        </p>
                    )}

                {renderQuestionInput()}
            </div>

            {state.settings?.feedbackMode === "instant" &&
                !revealed &&
                question.response_mode !== "review" && (
                    <button
                        type="button"
                        disabled={
                            !canCheckAnswer(
                                question,
                                answer,
                            )
                        }
                        onClick={() =>
                            checkAnswer(
                                question.question_id,
                            )
                        }
                        className="mt-3 rounded-lg bg-[var(--color-primary)] px-4 py-2 font-semibold text-white disabled:opacity-50"
                    >
                        Kiểm tra đáp án
                    </button>
                )}

            {revealed &&
                canGradeQuestion(question) && (
                    <p
                        role="status"
                        className={`mt-3 font-semibold ${
                            checkQuestionCorrectness(
                                question,
                                answer,
                            )
                                ? "text-[var(--color-success)]"
                                : "text-[var(--color-danger)]"
                        }`}
                    >
                        {checkQuestionCorrectness(
                            question,
                            answer,
                        )
                            ? "Chính xác!"
                            : "Chưa chính xác"}
                    </p>
                )}

            {revealed &&
                !aiGenerated &&
                question.question_record_id && (
                    <QuestionTools question={question} />
                )}

            {revealed &&
                question.explanation && (
                    <ExplanationBox
                        explanation={question.explanation}
                    />
                )}
        </div>
    );
}