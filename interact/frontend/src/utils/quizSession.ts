import type {
    Exam,
    Question,
    QuizSessionSettings,
    UserAnswer,
} from "../types/types";

export function randomQuestionIds(
    ids: number[],
    count: number,
): number[] {
    if (
        !Number.isInteger(count) ||
        count < 1 ||
        count > ids.length ||
        new Set(ids).size !== ids.length
    ) {
        throw new Error("Số câu hỏi ngẫu nhiên không hợp lệ.");
    }

    const shuffled = [...ids];

    for (let i = shuffled.length - 1; i > 0; i--) {
        const j = Math.floor(
            Math.random() * (i + 1),
        );

        [shuffled[i], shuffled[j]] = [
            shuffled[j],
            shuffled[i],
        ];
    }

    const selected = new Set(
        shuffled.slice(0, count),
    );

    return ids.filter((id) => selected.has(id));
}

export function buildSessionExam(
    exam: Exam,
    settings: QuizSessionSettings,
): Exam {
    const selected = new Set(settings.questionIds);

    const available = new Set(
        exam.questions.map((q) => q.question_id),
    );

    if (
        selected.size === 0 ||
        selected.size !== settings.questionIds.length ||
        available.size !== exam.questions.length ||
        [...selected].some((id) => !available.has(id))
    ) {
        throw new Error("Danh sách câu hỏi không hợp lệ.");
    }

    const duration = settings.durationMinutes;

    if (
        duration !== null &&
        (
            !Number.isInteger(duration) ||
            duration < 1 ||
            duration > 600
        )
    ) {
        throw new Error("Thời gian làm bài không hợp lệ.");
    }

    const questions = exam.questions
        .map((question, index) => ({
            ...question,
            session_source_index: index + 1,
        }))
        .filter((question) =>
            selected.has(question.question_id),
        );

    return {
        ...exam,
        questions,
        question_count: questions.length,
    };
}

export function canCheckAnswer(
    question: Question,
    answer: UserAnswer | undefined,
): boolean {
    if (!answer || question.response_mode === "review") {
        return false;
    }

    if (question.response_mode === "true_false") {
        const statements = question.statements ?? [];

        return (
            statements.length > 0 &&
            statements.every(
                (statement) =>
                    typeof answer.statement_values?.[
                        statement.label
                        ] === "boolean",
            )
        );
    }

    switch (question.type) {
        case "mcp":
            return Boolean(answer.selected_options?.length);

        case "true_false_ng":
            return Boolean(answer.true_false_value);

        case "fill_in":
            return (answer.fill_in_values ?? []).some(
                (value) => value.trim().length > 0,
            );

        case "matching": {
            const matches = (question.matches ?? []).filter(
                (match) => match.description,
            );

            return (
                matches.length > 0 &&
                matches.every(
                    (_, index) =>
                        Boolean(
                            answer.matching_selections?.[index],
                        ),
                )
            );
        }

        default:
            return false;
    }
}

export function shouldRevealAutomatically(
    question: Question,
): boolean {
    if (question.response_mode === "review") {
        return false;
    }

    if (question.response_mode === "true_false") {
        return true;
    }

    return (
        question.type === "true_false_ng" ||
        (
            question.type === "mcp" &&
            !question.multiple_choice
        )
    );
}