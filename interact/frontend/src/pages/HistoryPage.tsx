import { useEffect, useState } from "react";

import { useNavigate } from "react-router-dom";

import { useQuiz } from "../contexts/QuizContext";

import { getProcessedExams } from "../services/api";

import { isAiExamId } from "../services/aiExam";

import {
  ExamTitleEditor,
} from "../components/quiz/ExamTitleEditor";

import type {
  ProcessedExamSummary,
} from "../types/types";

type ExamFilter = "all" | "pdf" | "ai";

export function HistoryPage() {
  const [exams, setExams] =
      useState<ProcessedExamSummary[]>([]);

  const [loading, setLoading] =
      useState(true);

  const [error, setError] =
      useState<string | null>(null);

  const [retryCount, setRetryCount] =
      useState(0);

  const [filter, setFilter] =
      useState<ExamFilter>("all");

  const [query, setQuery] =
      useState("");

  const navigate = useNavigate();

  const { resetQuiz } = useQuiz();

  useEffect(() => {
    let ignore = false;

    async function loadHistory() {
      try {
        const result =
            await getProcessedExams();

        if (!ignore) {
          setExams(result);
        }
      } catch (requestError) {
        if (!ignore) {
          setError(
              requestError instanceof Error
                  ? requestError.message
                  : "Không thể tải thư viện đề.",
          );
        }
      } finally {
        if (!ignore) {
          setLoading(false);
        }
      }
    }

    void loadHistory();

    return () => {
      ignore = true;
    };
  }, [retryCount]);

  const retryHistory = () => {
    setLoading(true);
    setError(null);

    setRetryCount(
        (previous) => previous + 1,
    );
  };

  const redoExam = (examId: string) => {
    resetQuiz();

    navigate(
        `/quiz/${encodeURIComponent(examId)}`,
    );
  };

  const aiCount =
      exams.filter((exam) =>
          isAiExamId(exam.id),
      ).length;

  const pdfCount =
      exams.length - aiCount;

  const searchTerm =
      query.trim().toLocaleLowerCase("vi-VN");

  const visibleExams =
      exams.filter((exam) => {
        const aiGenerated =
            isAiExamId(exam.id);

        if (
            filter === "ai" &&
            !aiGenerated
        ) {
          return false;
        }

        if (
            filter === "pdf" &&
            aiGenerated
        ) {
          return false;
        }

        if (!searchTerm) return true;

        const searchableText = [
          exam.name,
          exam.subject ?? "",
          exam.source_file ?? "",
        ]
            .join(" ")
            .toLocaleLowerCase("vi-VN");

        return searchableText.includes(
            searchTerm,
        );
      });

  const filters: {
    value: ExamFilter;
    label: string;
    count: number;
  }[] = [
    {
      value: "all",
      label: "Tất cả",
      count: exams.length,
    },
    {
      value: "pdf",
      label: "Đề PDF",
      count: pdfCount,
    },
    {
      value: "ai",
      label: "Đề AI",
      count: aiCount,
    },
  ];

  return (
      <div className="mx-auto min-h-[calc(100vh-4rem)] w-full max-w-5xl px-6 py-10 text-[var(--color-text)]">

        <div className="mb-8">
          <p className="text-sm uppercase tracking-[0.25em] text-[var(--color-text-secondary)]">
            Thư viện học tập
          </p>

          <h1 className="mt-2 text-3xl font-semibold">
            Thư viện đề thi
          </h1>

          <p className="mt-2 text-[var(--color-text-secondary)]">
            Quản lý các đề trích xuất từ PDF,
            đề sinh bởi AI và làm lại bài
            với cấu hình tùy chọn.
          </p>
        </div>

        {!loading && !error && (
            <div className="mb-6 space-y-4">

              <input
                  type="search"
                  aria-label="Tìm kiếm đề thi"
                  placeholder="Tìm theo tên đề, môn học hoặc tài liệu..."
                  value={query}
                  onChange={(event) =>
                      setQuery(event.target.value)
                  }
                  className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-3 outline-none focus:border-[var(--color-primary)]"
              />

              <div className="flex flex-wrap gap-2">
                {filters.map((item) => (
                    <button
                        type="button"
                        key={item.value}
                        aria-pressed={
                            filter === item.value
                        }
                        onClick={() =>
                            setFilter(item.value)
                        }
                        className={`rounded-lg border px-3 py-2 text-sm font-medium ${
                            filter === item.value
                                ? "border-[var(--color-primary)] bg-[var(--color-primary)] text-white"
                                : "border-[var(--color-border)] bg-[var(--color-surface)] hover:bg-[var(--color-surface-hover)]"
                        }`}
                    >
                      {item.label} ({item.count})
                    </button>
                ))}
              </div>
            </div>
        )}

        {loading ? (
            <p
                role="status"
                className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-6"
            >
              Đang tải thư viện đề...
            </p>
        ) : error ? (
            <div
                role="alert"
                className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-6"
            >
              <p className="text-[var(--color-danger)]">
                {error}
              </p>

              <button
                  type="button"
                  onClick={retryHistory}
                  className="mt-3 rounded-md bg-[var(--color-primary)] px-4 py-2 text-white"
              >
                Thử lại
              </button>
            </div>
        ) : exams.length === 0 ? (
            <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-8 text-center">

              <p className="text-lg font-medium">
                Bạn chưa có đề thi nào.
              </p>

              <div className="mt-4 flex flex-wrap justify-center gap-3">
                <button
                    type="button"
                    onClick={() => navigate("/")}
                    className="rounded-md bg-[var(--color-primary)] px-4 py-2 text-white"
                >
                  Tải PDF lên
                </button>

                <button
                    type="button"
                    onClick={() =>
                        navigate("/ai-practice")
                    }
                    className="rounded-md border border-[var(--color-border)] px-4 py-2 font-medium"
                >
                  Tạo đề bằng AI
                </button>
              </div>
            </div>
        ) : visibleExams.length === 0 ? (
            <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-8 text-center">

              <p className="font-medium">
                Không tìm thấy đề thi phù hợp.
              </p>

              <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setFilter("all");
                  }}
                  className="mt-4 text-sm font-medium text-[var(--color-primary)]"
              >
                Xóa bộ lọc
              </button>
            </div>
        ) : (
            <div className="space-y-4">
              {visibleExams.map((exam) => {
                const aiGenerated =
                    isAiExamId(exam.id);

                return (
                    <article
                        key={exam.id}
                        className="flex flex-col gap-4 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">

                        <div className="mb-2 flex flex-wrap items-center gap-2">

                                        <span
                                            className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                                                aiGenerated
                                                    ? "border-[var(--color-primary)] bg-[var(--color-primary-light)] text-[var(--color-primary)]"
                                                    : "border-[var(--color-border)] bg-[var(--color-bg-secondary)] text-[var(--color-text-secondary)]"
                                            }`}
                                        >
                                            {aiGenerated
                                                ? "AI Practice"
                                                : "PDF Quiz"}
                                        </span>

                          {exam.subject && (
                              <span className="text-xs text-[var(--color-text-muted)]">
                                                {exam.subject}
                                            </span>
                          )}
                        </div>

                        <h2 className="truncate text-lg font-semibold">
                          {exam.name}
                        </h2>

                        <ExamTitleEditor
                            examId={exam.id}
                            name={exam.name}
                            onRenamed={(name) =>
                                setExams(
                                    (previous) =>
                                        previous.map(
                                            (item) =>
                                                item.id === exam.id
                                                    ? {
                                                      ...item,
                                                      name,
                                                    }
                                                    : item,
                                        ),
                                )
                            }
                        />

                        <p className="mt-1 truncate text-sm text-[var(--color-text-secondary)]">
                          {aiGenerated
                              ? `Tài liệu tham chiếu: ${
                                  exam.source_file ||
                                  "Đề cương học tập"
                              }`
                              : exam.source_file ||
                              "Tệp PDF"}
                        </p>

                        <p className="mt-1 text-sm text-[var(--color-text-muted)]">
                          {exam.question_count} câu hỏi
                          {" · "}

                          {new Date(
                              exam.uploaded_at,
                          ).toLocaleString("vi-VN")}

                          {!aiGenerated &&
                              !exam.has_source_pdf &&
                              " · Không còn PDF gốc"}
                        </p>
                      </div>

                      <div className="flex shrink-0 flex-wrap gap-2">

                        <button
                            type="button"
                            onClick={() =>
                                navigate(
                                    `/exams/${encodeURIComponent(exam.id)}`,
                                )
                            }
                            className="rounded-md border border-[var(--color-border)] px-4 py-2 text-sm hover:bg-[var(--color-surface-hover)]"
                        >
                          Xem câu hỏi
                        </button>

                        <button
                            type="button"
                            onClick={() =>
                                redoExam(exam.id)
                            }
                            className="rounded-md bg-[var(--color-primary)] px-4 py-2 text-sm font-medium text-white hover:opacity-90"
                        >
                          Làm bài
                        </button>
                      </div>
                    </article>
                );
              })}
            </div>
        )}
      </div>
  );
}