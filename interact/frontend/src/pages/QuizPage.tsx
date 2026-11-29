import { userErrorMessage } from "../utils/userMessages";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuiz } from "../contexts/QuizContext";
import { getExam } from "../services/api";
import { MOCK_EXAMS, MOCK_EXAM } from "../data/mockData";
import {
  QuizSessionSetup,
  QuizSessionTimer,
} from "../components/quiz/QuizSessionSetup";
import {
  canGradeQuestion,
  checkQuestionCorrectness,
} from "../services/stats";
import type { Exam } from "../types/types";
import { QuizProgress } from "../components/quiz/QuizProgress";
import { QuestionContent } from "../components/quiz/QuestionContent";
import { QuestionCard } from "../components/quiz/QuestionCard";
import { QuizNavigation } from "../components/quiz/QuizNavigation";

/**
 * Main quiz taking page.
 */
export function QuizPage() {
  const { examId } = useParams<{ examId: string }>();
  const [round, setRound] = useState(0);

  if (!examId) return null;

  return (
    <QuizEntry
      key={`${examId}:${round}`}
      examId={examId}
      onRestart={() => setRound((value) => value + 1)}
    />
  );
}

function QuizEntry({
  examId,
  onRestart,
}: {
  examId: string;
  onRestart: () => void;
}) {
  const navigate = useNavigate();
  const { startQuiz, resetQuiz } = useQuiz();

  const mockExam = MOCK_EXAMS.find(
    (exam) => exam.id === examId,
  ) ?? (MOCK_EXAM.id === examId ? MOCK_EXAM : null);

  const [exam, setExam] = useState<Exam | null>(mockExam);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    if (mockExam) return;

    let cancelled = false;

    getExam(examId)
      .then((loaded) => {
        if (!cancelled) setExam(loaded);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;

        setError(
          userErrorMessage(reason, "Không thể tải đề thi."),
        );
      });

    return () => {
      cancelled = true;
    };
  }, [examId, mockExam]);

  const cancel = () => {
    resetQuiz();

    navigate(
      mockExam
        ? "/"
        : `/exams/${encodeURIComponent(examId)}`,
      { replace: true },
    );
  };

  if (started) {
    return <ActiveQuizPage onRestart={onRestart} />;
  }

  if (error || (exam && !exam.questions.length)) {
    return (
      <div className="mx-auto max-w-xl space-y-4 p-8">
        <p role="alert">
          {error ?? "Đề thi không có câu hỏi."}
        </p>

        <button
          onClick={cancel}
          className="text-[var(--color-primary)]"
        >
          Quay lại
        </button>
      </div>
    );
  }

  if (!exam) {
    return (
      <div role="status" className="p-10 text-center">
        Đang tải danh sách câu hỏi...
      </div>
    );
  }

  return (
    <QuizSessionSetup
      exam={exam}
      onCancel={cancel}
      onStart={(settings, title) => {
        startQuiz({ ...exam, title }, settings);
        setStarted(true);
      }}
    />
  );
}

function ActiveQuizPage({
  onRestart,
}: {
  onRestart: () => void;
}) {
  const navigate = useNavigate();
  const {
    state,
    currentQuestion,
    nextQuestion,
    prevQuestion,
    submitQuiz,
    resetQuiz,
  } = useQuiz();
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  if (!state.exam || !currentQuestion) {
    return null;
  }

  const gradedQuestions = state.exam.questions.filter(
    canGradeQuestion,
  );

  const correctCount = gradedQuestions.filter(
    (question) => checkQuestionCorrectness(
      question,
      state.answers[question.question_id],
    ),
  ).length;

  const handleBack = () => {
    if (confirm("Bạn có chắc muốn rời khỏi bài làm không? Tiến độ hiện tại sẽ bị mất.")) {
      resetQuiz();
      navigate("/");
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-6 min-h-[calc(100vh-64px)] flex flex-col relative animate-fade-in">
      {/* Top Bar */}
      <div className="flex items-center justify-between mb-6 pb-4 border-b border-[var(--color-border)]">
        <div className="flex items-center gap-4">
          <button
            onClick={handleBack}
            className="flex items-center text-sm font-medium text-[var(--color-text-secondary)] hover:text-[var(--color-text)] transition-colors bg-[var(--color-surface)] px-3 py-1.5 rounded-md border border-[var(--color-border)] hover:bg-[var(--color-surface-hover)]"
          >
            <svg className="w-4 h-4 mr-1.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M10 19l-7-7m0 0l7-7m-7 7h18" />
            </svg>
            Quay lại
          </button>
          <h2 className="text-lg font-bold text-[var(--color-text)] hidden sm:block truncate max-w-md">
            {state.exam.title}
          </h2>
        </div>
        
        <div className="flex items-center gap-3">
          {state.deadline !== null && (
            <QuizSessionTimer
              key={state.start_time}
              deadline={state.deadline}
              submitted={state.is_submitted}
              onExpire={submitQuiz}
            />
          )}

          <span className="font-mono text-sm font-semibold text-[var(--color-primary)] bg-[var(--color-primary-light)] px-3 py-1 rounded-full">
            {state.current_index + 1} / {state.exam.question_count}
          </span>
          <button
            onClick={() => setIsSidebarOpen(!isSidebarOpen)}
            className="lg:hidden p-2 rounded-md bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-text-secondary)]"
          >
            <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 6h16M4 12h16m-7 6h7" />
            </svg>
          </button>
        </div>
      </div>

      {state.is_submitted && (
        <section className="mb-6 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5">
          <h3 className="text-lg font-bold">
            Kết quả làm bài
          </h3>

          <p className="mt-2 text-2xl font-semibold text-[var(--color-primary)]">
            {gradedQuestions.length
              ? `${Math.round(correctCount * 100 / gradedQuestions.length)}%`
              : "Chưa có đáp án xác minh"}
          </p>

          <p className="mt-2 text-sm text-[var(--color-text-secondary)]">
            Đúng {correctCount}/{gradedQuestions.length} câu có thể chấm.
            Tổng số câu: {state.exam.question_count}.
          </p>

          {state.settings?.saveProgress === false && (
            <p className="mt-1 text-sm text-[var(--color-text-muted)]">
              Phiên này không được lưu vào tiến trình học tập.
            </p>
          )}

          <button
            type="button"
            onClick={onRestart}
            className="mt-4 rounded-lg bg-[var(--color-primary)] px-4 py-2 font-semibold text-white"
          >
            Làm lại bài
          </button>
        </section>
      )}

      {state.exam.document_context && <details className="mb-4 rounded-lg border border-[var(--color-border)] p-4" open>
        <summary className="cursor-pointer font-semibold">Dữ kiện chung của đề</summary>
        <QuestionContent content={state.exam.document_context} className="mt-2 text-sm" />
      </details>}
      <div className="mb-6">
        <QuizProgress />
      </div>

      <div className="flex flex-1 gap-8 relative">
        {/* Main Content Area */}
        <div className="flex-1 w-full flex flex-col">
          <QuestionCard 
            key={currentQuestion.question_id} 
            question={currentQuestion} 
            questionIndex={state.current_index} 
          />
          
          {/* Mobile Navigation Controls (Footer) */}
          <div className="mt-8 flex justify-between items-center lg:hidden">
            <button
              onClick={() => prevQuestion()}
              disabled={state.current_index === 0}
              className="px-4 py-2 rounded-md font-medium border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-text)] disabled:opacity-50 disabled:cursor-not-allowed"
            >
              Câu trước
            </button>
            
            {state.current_index === state.exam.question_count - 1 && !state.is_submitted ? (
              <button
                onClick={() => submitQuiz()}
                className="px-6 py-2 rounded-md font-bold bg-[var(--color-success)] text-white hover:opacity-90"
              >
                Nộp bài
              </button>
            ) : (
              <button
                onClick={() => nextQuestion()}
                disabled={state.current_index === state.exam.question_count - 1}
                className="px-6 py-2 rounded-md font-medium bg-[var(--color-primary)] text-white hover:bg-[var(--color-primary-hover)] disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Câu tiếp
              </button>
            )}
          </div>
        </div>

        {/* Right Sidebar (Desktop) / Drawer (Mobile) */}
        <div className={`
          fixed inset-y-0 right-0 z-40 w-72 bg-[var(--color-bg)] border-l border-[var(--color-border)] p-6 shadow-xl transform transition-transform duration-300 ease-in-out lg:relative lg:translate-x-0 lg:shadow-none lg:w-80 lg:border-l lg:border-[var(--color-border)] lg:p-4 lg:bg-transparent
          ${isSidebarOpen ? 'translate-x-0' : 'translate-x-full lg:translate-x-0'}
        `}>
          <div className="flex justify-between items-center mb-6 lg:hidden">
            <h3 className="font-bold text-[var(--color-text)]">Điều hướng câu hỏi</h3>
            <button onClick={() => setIsSidebarOpen(false)} className="p-2 text-[var(--color-text-muted)]">
              <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
          <QuizNavigation />
        </div>
        
        {/* Overlay for mobile sidebar */}
        {isSidebarOpen && (
          <div 
            className="fixed inset-0 bg-black/20 z-30 lg:hidden"
            onClick={() => setIsSidebarOpen(false)}
          ></div>
        )}
      </div>
    </div>
  );
}
