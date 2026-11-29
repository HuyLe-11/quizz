import { useEffect, useRef, useState, type FormEvent } from "react";

import {
    ApiHttpError,
    generateSyllabusQuestions,
    getAttemptedExams,
    getSyllabi,
    uploadSyllabus,
    type GeneratedSyllabusQuestion,
    type SyllabusDocument,
    type SyllabusQuestionGenerationResult,
} from "../services/api";
import type { AttemptedExam } from "../services/attemptHistory";

const fieldClassName = "mt-1 w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-[var(--color-text)] outline-none focus:border-[var(--color-primary)]";
const cardClassName = "rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5";
const attemptDate = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short" });

type AttemptHistory =
    | { status: "loading" }
    | { status: "error"; message: string }
    | { status: "ready"; exams: AttemptedExam[] };

export function AIPracticePage() {
    const [syllabi, setSyllabi] = useState<SyllabusDocument[]>([]);
    const [selectedId, setSelectedId] = useState("");
    const [loadingSyllabi, setLoadingSyllabi] = useState(true);
    const [syllabusError, setSyllabusError] = useState<string | null>(null);
    const [refreshKey, setRefreshKey] = useState(0);

    const [file, setFile] = useState<File | null>(null);
    const [title, setTitle] = useState("");
    const [subject, setSubject] = useState("");
    const [uploading, setUploading] = useState(false);
    const [uploadMessage, setUploadMessage] = useState<string | null>(null);

    const [topic, setTopic] = useState("");
    const [questionCount, setQuestionCount] = useState(5);
    const [difficulty, setDifficulty] = useState<"easy" | "medium" | "hard">("medium");
    const [generating, setGenerating] = useState(false);
    const generationInFlight = useRef(false);
    const [useHistory, setUseHistory] = useState(false);
    const [examId, setExamId] = useState("");
    const [history, setHistory] = useState<AttemptHistory>({ status: "loading" });
    const [historyRevision, setHistoryRevision] = useState(0);
    const [generationError, setGenerationError] = useState<string | null>(null);
    const [result, setResult] = useState<SyllabusQuestionGenerationResult | null>(null);
    const [answers, setAnswers] = useState<Record<number, number>>({});
    const selectedExam = history.status === "ready"
        ? history.exams.find((exam) => exam.id === examId)
        : undefined;

    useEffect(() => {
        if (!useHistory) return;
        const controller = new AbortController();
        void getAttemptedExams(controller.signal).then((exams) => {
            if (!controller.signal.aborted) setHistory({ status: "ready", exams });
        }).catch((error: unknown) => {
            if (!controller.signal.aborted) {
                setHistory({
                    status: "error",
                    message: error instanceof Error ? error.message : "Không thể tải lịch sử làm bài.",
                });
            }
        });
        return () => controller.abort();
    }, [useHistory, historyRevision]);

    function reloadHistory() {
        setExamId("");
        setHistory({ status: "loading" });
        setHistoryRevision((revision) => revision + 1);
    }

    useEffect(() => {
        let active = true;
        setLoadingSyllabi(true);
        setSyllabusError(null);
        void getSyllabi().then((documents) => {
            if (!active) return;
            setSyllabi(documents);
            setSelectedId((current) =>
                documents.some((document) => document.document_id === current)
                    ? current
                    : documents[0]?.document_id ?? "",
            );
        }).catch((error: unknown) => {
            if (active) {
                setSyllabusError(
                    error instanceof Error ? error.message : "Không thể tải danh sách đề cương.",
                );
            }
        }).finally(() => {
            if (active) setLoadingSyllabi(false);
        });
        return () => { active = false; };
    }, [refreshKey]);

    async function handleUpload(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (!file || !title.trim()) {
            setUploadMessage("Chọn file PDF và nhập tiêu đề đề cương.");
            return;
        }
        if (!file.name.toLowerCase().endsWith(".pdf")) {
            setUploadMessage("Vui lòng chọn file PDF.");
            return;
        }

        setUploading(true);
        setUploadMessage(null);
        setSyllabusError(null);
        try {
            const uploaded = await uploadSyllabus(file, title.trim(), subject.trim() || undefined);
            setSelectedId(uploaded.document_id);
            setUploadMessage(`Đã tải đề cương lên (${uploaded.chunk_count} đoạn).`);
            setFile(null);
            setTitle("");
            setSubject("");
            const input = document.getElementById("syllabus-pdf") as HTMLInputElement | null;
            if (input) input.value = "";
            setRefreshKey((value) => value + 1);
        } catch (error) {
            setUploadMessage(
                error instanceof Error ? error.message : "Không thể tải đề cương lên.",
            );
        } finally {
            setUploading(false);
        }
    }

    async function handleGenerate(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (generationInFlight.current || uploading || !selectedId || !topic.trim()
            || (useHistory && !selectedExam)) return;
        generationInFlight.current = true;
        setGenerating(true);
        setGenerationError(null);
        setResult(null);
        setAnswers({});
        try {
            const generated = await generateSyllabusQuestions(selectedId, {
                topic: topic.trim(),
                question_count: questionCount,
                difficulty,
                language: "vi",
                ...(useHistory && selectedExam ? { exam_id: selectedExam.id } : {}),
            });
            setResult(generated);
        } catch (error) {
            if (error instanceof ApiHttpError && error.status === 404 && error.message === "Exam not found.") {
                reloadHistory();
                setGenerationError("Đề thi đã chọn không còn tồn tại hoặc bạn không có quyền truy cập. Hãy chọn đề khác hoặc tắt cá nhân hóa.");
            } else if (error instanceof ApiHttpError && (error.status === 429
                || (error.status === 503 && /quota/i.test(error.message)))) {
                setGenerationError("Dịch vụ AI tạm hết hạn mức. Hãy thử lại sau.");
            } else if (error instanceof ApiHttpError && [502, 504].includes(error.status)) {
                setGenerationError("Dịch vụ AI không tạo được câu hỏi hoặc phản hồi quá lâu. Hãy thử lại sau.");
            } else {
                setGenerationError(error instanceof Error ? error.message : "Không thể tạo câu hỏi lúc này.");
            }
        } finally {
            generationInFlight.current = false;
            setGenerating(false);
        }
    }

    return (
        <div className="mx-auto min-h-[calc(100vh-4rem)] w-full max-w-5xl px-4 py-8 text-[var(--color-text)] sm:px-6">
            <header className="mb-7">
                <p className="text-sm font-medium uppercase tracking-[0.2em] text-[var(--color-primary)]">
                    Học tập với AI
                </p>
                <h1 className="mt-2 text-3xl font-semibold">AI Practice</h1>
                <p className="mt-2 text-[var(--color-text-secondary)]">
                    Tạo câu hỏi trắc nghiệm từ phạm vi môn học trong đề cương của bạn.
                </p>
            </header>

            <div className="grid gap-5 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
                <section className={cardClassName} aria-labelledby="syllabus-heading">
                    <h2 id="syllabus-heading" className="text-lg font-semibold">Đề cương</h2>
                    {loadingSyllabi ? (
                        <p role="status" className="mt-3 text-sm text-[var(--color-text-secondary)]">Đang tải danh sách đề cương…</p>
                    ) : syllabusError ? (
                        <p role="alert" className="mt-3 text-sm text-[var(--color-danger)]">{syllabusError}</p>
                    ) : syllabi.length === 0 ? (
                        <p className="mt-3 text-sm text-[var(--color-text-secondary)]">Bạn chưa có đề cương. Tải PDF lên bên dưới để bắt đầu.</p>
                    ) : (
                        <label className="mt-4 block text-sm font-medium">
                            Chọn đề cương
                            <select className={fieldClassName} value={selectedId} disabled={generating} onChange={(event) => {
                                setSelectedId(event.target.value);
                                setResult(null);
                                setAnswers({});
                            }}>
                                {syllabi.map((document) => (
                                    <option key={document.document_id} value={document.document_id}>
                                        {document.title}{document.subject ? ` · ${document.subject}` : ""}
                                    </option>
                                ))}
                            </select>
                        </label>
                    )}

                    <form className="mt-6 space-y-3 border-t border-[var(--color-border)] pt-5" onSubmit={handleUpload}>
                        <h3 className="font-medium">Tải đề cương PDF</h3>
                        <label className="block text-sm font-medium" htmlFor="syllabus-title">
                            Tiêu đề
                            <input id="syllabus-title" className={fieldClassName} value={title} maxLength={300} required onChange={(event) => setTitle(event.target.value)} />
                        </label>
                        <label className="block text-sm font-medium" htmlFor="syllabus-subject">
                            Môn học (không bắt buộc)
                            <input id="syllabus-subject" className={fieldClassName} value={subject} maxLength={200} onChange={(event) => setSubject(event.target.value)} />
                        </label>
                        <label className="block text-sm font-medium" htmlFor="syllabus-pdf">
                            File PDF
                            <input id="syllabus-pdf" className={`${fieldClassName} file:mr-3 file:rounded-md file:border-0 file:bg-[var(--color-primary-light)] file:px-3 file:py-1`} type="file" accept="application/pdf,.pdf" required onChange={(event) => {
                                const nextFile = event.target.files?.[0] ?? null;
                                setFile(nextFile);
                                if (nextFile && !title.trim()) {
                                    setTitle(nextFile.name.replace(/\.pdf$/i, ""));
                                }
                            }} />
                        </label>
                        {uploadMessage && <p role="status" className="text-sm text-[var(--color-text-secondary)]">{uploadMessage}</p>}
                        <button type="submit" disabled={uploading || generating} className="rounded-lg bg-[var(--color-primary)] px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-wait disabled:opacity-60">
                            {uploading ? "Đang tải và xử lý…" : "Tải đề cương lên"}
                        </button>
                    </form>
                </section>

                <section className={cardClassName} aria-labelledby="generate-heading">
                    <h2 id="generate-heading" className="text-lg font-semibold">Tạo câu hỏi ôn tập</h2>
                    <form className="mt-4" onSubmit={handleGenerate} aria-busy={generating}>
                        <fieldset className="min-w-0 space-y-4" disabled={generating}>
                        <label className="block text-sm font-medium" htmlFor="practice-topic">
                            Chủ đề
                            <input id="practice-topic" className={fieldClassName} value={topic} maxLength={300} required placeholder="Ví dụ: Minimax và alpha-beta pruning" onChange={(event) => setTopic(event.target.value)} />
                        </label>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <label className="block text-sm font-medium" htmlFor="practice-count">
                                Số câu (1–10)
                                <input id="practice-count" className={fieldClassName} type="number" min={1} max={10} value={questionCount} onChange={(event) => setQuestionCount(Number(event.target.value))} />
                            </label>
                            <label className="block text-sm font-medium" htmlFor="practice-difficulty">
                                Độ khó
                                <select id="practice-difficulty" className={fieldClassName} value={difficulty} onChange={(event) => setDifficulty(event.target.value as typeof difficulty)}>
                                    <option value="easy">Dễ</option>
                                    <option value="medium">Trung bình</option>
                                    <option value="hard">Khó</option>
                                </select>
                            </label>
                        </div>
                        <div className="space-y-3 rounded-lg border border-[var(--color-border)] p-3">
                            <label className="flex items-start gap-2 text-sm font-medium">
                                <input
                                    className="mt-0.5 accent-[var(--color-primary)]"
                                    type="checkbox"
                                    checked={useHistory}
                                    onChange={(event) => {
                                        setUseHistory(event.target.checked);
                                        setGenerationError(null);
                                        if (event.target.checked) reloadHistory();
                                    }}
                                />
                                Cá nhân hóa dựa trên lịch sử làm bài
                            </label>
                            {useHistory && (
                                <>
                                    <p className="text-sm text-[var(--color-text-secondary)]">
                                        AI sẽ phân tích lịch sử trả lời đúng/sai của bạn, kết hợp với đề cương để sinh câu hỏi tập trung vào kiến thức và kỹ năng cần cải thiện.
                                        Hãy chọn đề thi và đề cương cùng môn học.
                                    </p>
                                    {history.status === "loading" && <p role="status" className="text-sm">Đang tải lịch sử làm bài…</p>}
                                    {history.status === "error" && (
                                        <div className="space-y-2 text-sm">
                                            <p role="alert" className="text-[var(--color-danger)]">Không thể tải lịch sử làm bài. {history.message}</p>
                                            <button type="button" onClick={reloadHistory} className="font-medium text-[var(--color-primary)] underline">Tải lại lịch sử</button>
                                            <p>Tắt cá nhân hóa để tiếp tục với đề cương.</p>
                                        </div>
                                    )}
                                    {history.status === "ready" && (history.exams.length ? (
                                        <label className="block text-sm font-medium">
                                            Chọn đề thi đã luyện tập
                                            <select className={fieldClassName} required value={examId} onChange={(event) => {
                                                setExamId(event.target.value);
                                                setGenerationError(null);
                                            }}>
                                                <option value="">Chọn một đề thi</option>
                                                {history.exams.map((exam) => (
                                                    <option key={exam.id} value={exam.id}>
                                                        {exam.title} · {exam.attemptCount} lượt · {exam.latestScore}% · {attemptDate.format(exam.latestCompletedAt)}
                                                    </option>
                                                ))}
                                            </select>
                                            {!selectedExam && <span className="mt-1 block text-[var(--color-text-secondary)]">Chọn đề thi để tạo câu hỏi có sử dụng lịch sử.</span>}
                                        </label>
                                    ) : <p role="status" className="text-sm">Bạn chưa có lịch sử làm bài. Tắt cá nhân hóa để tiếp tục với đề cương.</p>)}
                                </>
                            )}
                        </div>
                        {generationError && <p role="alert" className="text-sm text-[var(--color-danger)]">{generationError}</p>}
                        <button type="submit" disabled={generating || uploading || !selectedId || !topic.trim() || (useHistory && !selectedExam)} className="rounded-lg bg-[var(--color-primary)] px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50">
                            {generating ? "AI đang tạo câu hỏi…" : "Tạo câu hỏi"}
                        </button>
                        </fieldset>
                    </form>
                    {result?.status === "insufficient_context" && (
                        <p role="status" className="mt-5 rounded-lg border border-[var(--color-warning)] bg-[var(--color-warning-light)] p-4 text-sm">
                            {result.message || "Đề cương chưa có đủ nội dung phù hợp cho chủ đề này."}
                        </p>
                    )}
                </section>
            </div>

            {result?.status === "generated" && (
                <section className="mt-7 space-y-4" aria-label="Câu hỏi được tạo">
                    <div>
                        <h2 className="text-xl font-semibold [overflow-wrap:anywhere]">{result.questions.length} câu hỏi · {result.document_title}</h2>
                        <p className="mt-1 text-sm text-[var(--color-text-secondary)]">Chọn một đáp án để xem kết quả và giải thích.</p>
                    </div>
                    {result.questions.map((question, index) => (
                        <QuestionResultCard
                            key={`${result.document_id}-${index}`}
                            question={question}
                            index={index}
                            selectedAnswer={answers[index]}
                            onSelect={(optionIndex) => setAnswers((previous) => ({
                                ...previous,
                                [index]: optionIndex,
                            }))}
                        />
                    ))}
                </section>
            )}
        </div>
    );
}

export function QuestionResultCard({
    question,
    index,
    selectedAnswer,
    onSelect,
}: {
    question: GeneratedSyllabusQuestion;
    index: number;
    selectedAnswer: number | undefined;
    onSelect: (optionIndex: number) => void;
}) {
    const revealed = selectedAnswer !== undefined;
    const isCorrect = selectedAnswer === question.correct_answer_index;
    const pages = [...new Set(question.source_references.flatMap((source) => source.source_pages))];

    return (
        <article className={cardClassName}>
            <h3 className="font-semibold">Câu {index + 1}</h3>
            <PracticeText content={question.question} />
            <div className="mt-4 grid gap-2">
                {question.options.map((option, optionIndex) => {
                    const isAnswer = optionIndex === question.correct_answer_index;
                    const isSelected = optionIndex === selectedAnswer;
                    const stateClass = !revealed
                        ? "border-[var(--color-border)] hover:bg-[var(--color-surface-hover)]"
                        : isAnswer
                            ? "border-[var(--color-success)] bg-[var(--color-success-light)]"
                            : isSelected
                                ? "border-[var(--color-danger)] bg-[var(--color-danger-light)]"
                                : "border-[var(--color-border)] opacity-75";
                    return (
                        <button
                            key={option.label}
                            type="button"
                            disabled={revealed}
                            onClick={() => onSelect(optionIndex)}
                            className={`flex items-start gap-3 rounded-lg border p-3 text-left text-sm transition-colors disabled:cursor-default ${stateClass}`}
                        >
                            <span className="shrink-0 font-semibold">{option.label}.</span>
                            <PracticeText content={option.content} />
                        </button>
                    );
                })}
            </div>
            {revealed && (
                <div className="mt-4 space-y-3 border-t border-[var(--color-border)] pt-4 text-sm">
                    <p className={`font-semibold ${isCorrect ? "text-[var(--color-success)]" : "text-[var(--color-danger)]"}`}>
                        {isCorrect ? "Chính xác!" : `Chưa chính xác. Đáp án: ${question.correct_answer}.`}
                    </p>
                    <div><span className="font-medium">Giải thích:</span><PracticeText content={question.explanation} /></div>
                    <p className="text-[var(--color-text-secondary)]">
                        <span className="font-medium">Mức grounding: </span>
                        {question.grounding_type === "source_supported"
                            ? "Đáp án được nội dung đề cương hỗ trợ trực tiếp."
                            : "Chủ đề thuộc đề cương; câu trả lời dùng thêm kiến thức học thuật."}
                    </p>
                    <p className="text-[var(--color-text-secondary)]">
                        <span className="font-medium">Trang nguồn: </span>
                        {pages.length ? pages.join(", ") : "Không có thông tin trang"}
                    </p>
                </div>
            )}
        </article>
    );
}

function PracticeText({ content }: { content: string }) {
    // Render model output as React text, including any HTML-like SQL or code.
    const parts = content.split(/```[^\r\n]*\r?\n([\s\S]*?)```/);
    return (
        <span className="block min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">
            {parts.map((part, index) => index % 2 === 0 ? part : (
                <code key={index} className="my-2 block rounded border border-[var(--color-border)] bg-[var(--color-bg-secondary)] p-2 font-mono text-sm">
                    {part}
                </code>
            ))}
        </span>
    );
}
