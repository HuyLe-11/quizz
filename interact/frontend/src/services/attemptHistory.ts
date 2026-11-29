/** Fields used from GET /api/attempts. Keep raw answers out of page state. */
export interface AttemptSummaryRow {
    exam_id: string;
    exam_title: string;
    score: number;
    completed_at: number;
}

export interface AttemptedExam {
    id: string;
    title: string;
    attemptCount: number;
    latestScore: number;
    latestCompletedAt: number;
}

export function summarizeAttemptedExams(attempts: AttemptSummaryRow[]): AttemptedExam[] {
    const exams = new Map<string, AttemptedExam>();
    for (const attempt of attempts) {
        const current = exams.get(attempt.exam_id);
        if (current && attempt.completed_at <= current.latestCompletedAt) {
            current.attemptCount++;
            continue;
        }
        exams.set(attempt.exam_id, {
            id: attempt.exam_id,
            title: attempt.exam_title,
            attemptCount: (current?.attemptCount ?? 0) + 1,
            latestScore: attempt.score,
            latestCompletedAt: attempt.completed_at,
        });
    }
    return [...exams.values()].sort((a, b) => b.latestCompletedAt - a.latestCompletedAt);
}
