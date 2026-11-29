import { useQuiz } from "../../contexts/QuizContext";
import type { Question } from "../../types/types";
import { QuestionContent } from "./QuestionContent";

export function StatementQuestion({ question }: { question: Question }) {
  const { state, setAnswer } = useQuiz();
  const revealed = state.is_submitted ||
      Boolean(state.checked_questions[question.question_id]);
  const answer = state.answers[question.question_id];
  const values = answer?.statement_values ?? {};
  const statements = question.statements ?? [];

  return (
    <div className="space-y-4">
      {statements.map((s) => (
        <fieldset key={s.label} className="rounded-lg border border-[var(--color-border)] p-4">
          <legend className="px-1 font-semibold">{s.label})</legend>
          <QuestionContent content={s.content} inlineImages={question.inline_images} />
          <div className="mt-3 flex gap-3">
            {([true, false] as const).map((value) => {
              const selected = values[s.label] === value;
              return (
                <button
                  type="button"
                  key={String(value)}
                  aria-pressed={selected}
                  disabled={revealed}
                  onClick={() => setAnswer(question.question_id, {
                    ...answer,
                    question_id: question.question_id,
                    statement_values: { ...values, [s.label]: value },
                  })}
                  className={`flex-1 rounded-md border p-3 ${selected ? "border-[var(--color-primary)] bg-[var(--color-primary-light)] font-semibold" : "border-[var(--color-border)]"}`}
                >{value ? "Đúng" : "Sai"}</button>
              );
            })}
          </div>
          {revealed && (typeof s.correct_answer === "boolean" ? (
            <p className="mt-2 text-sm">Đáp án: {s.correct_answer ? "Đúng" : "Sai"}</p>
          ) : <p className="mt-2 text-sm text-[var(--color-text-muted)]">Chưa có đáp án xác minh.</p>)}
        </fieldset>
      ))}
      <p className="text-sm text-[var(--color-text-muted)]">
        Đã trả lời {statements.filter((s) => typeof values[s.label] === "boolean").length}/{statements.length} mệnh đề
      </p>
    </div>
  );
}
