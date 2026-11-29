import {
    useEffect,
    useRef,
    useState,
    type FormEvent,
} from "react";

import { useNavigate } from "react-router-dom";

import {
    generateSyllabusQuestions,
    getSyllabi,
    uploadSyllabus,
    type SyllabusDocument,
} from "../services/api";

import {
    createAiExamDraft,
    getAiExamOwner,
    saveAiExam,
    type AiExamDraft,
} from "../services/aiExam";

const fieldClassName =
    "mt-1 w-full rounded-lg border " +
    "border-[var(--color-border)] " +
    "bg-[var(--color-surface)] px-3 py-2 " +
    "text-[var(--color-text)] outline-none " +
    "focus:border-[var(--color-primary)] " +
    "disabled:opacity-60";

const cardClassName =
    "rounded-xl border border-[var(--color-border)] " +
    "bg-[var(--color-surface)] p-5";

const buttonClassName =
    "rounded-lg bg-[var(--color-primary)] " +
    "px-4 py-2.5 text-sm font-semibold text-white " +
    "hover:opacity-90 disabled:cursor-not-allowed " +
    "disabled:opacity-50";

type Difficulty = "easy" | "medium" | "hard";

function getErrorMessage(
    error: unknown,
    fallback: string,
): string {
    return error instanceof Error
        ? error.message
        : fallback;
}

export function AIPracticePage() {
    const navigate = useNavigate();

    const [syllabi, setSyllabi] =
        useState<SyllabusDocument[]>([]);

    const [selectedId, setSelectedId] =
        useState("");

    const [loadingSyllabi, setLoadingSyllabi] =
        useState(true);

    const [syllabusError, setSyllabusError] =
        useState<string | null>(null);

    const [refreshKey, setRefreshKey] =
        useState(0);

    const [file, setFile] =
        useState<File | null>(null);

    const [title, setTitle] =
        useState("");

    const [subject, setSubject] =
        useState("");

    const [uploading, setUploading] =
        useState(false);

    const [uploadMessage, setUploadMessage] =
        useState<string | null>(null);

    const [topic, setTopic] =
        useState("");

    const [questionCount, setQuestionCount] =
        useState(5);

    const [difficulty, setDifficulty] =
        useState<Difficulty>("medium");

    const [generating, setGenerating] =
        useState(false);

    const [generationError, setGenerationError] =
        useState<string | null>(null);

    const [generationMessage, setGenerationMessage] =
        useState<string | null>(null);

    const [draft, setDraft] =
        useState<AiExamDraft | null>(null);

    const [saving, setSaving] =
        useState(false);

    const [saveError, setSaveError] =
        useState<string | null>(null);

    const operationRef = useRef(false);

    const fileInputRef =
        useRef<HTMLInputElement>(null);

    const busy =
        uploading || generating || saving;

    const selectedSyllabus =
        syllabi.find(
            (document) =>
                document.document_id === selectedId,
        );

    const validCount =
        Number.isInteger(questionCount) &&
        questionCount >= 1 &&
        questionCount <= 10;

    useEffect(() => {
        let active = true;

        void getSyllabi()
            .then((documents) => {
                if (!active) return;

                setSyllabi(documents);

                setSelectedId((current) =>
                    documents.some(
                        (document) =>
                            document.document_id === current,
                    )
                        ? current
                        : documents[0]?.document_id ?? "",
                );
            })
            .catch((error: unknown) => {
                if (active) {
                    setSyllabusError(
                        getErrorMessage(
                            error,
                            "Không thể tải danh sách đề cương.",
                        ),
                    );
                }
            })
            .finally(() => {
                if (active) {
                    setLoadingSyllabi(false);
                }
            });

        return () => {
            active = false;
        };
    }, [refreshKey]);

    const retrySyllabi = () => {
        setLoadingSyllabi(true);
        setSyllabusError(null);
        setRefreshKey((value) => value + 1);
    };

    const clearGeneratedExam = () => {
        setDraft(null);
        setGenerationError(null);
        setGenerationMessage(null);
        setSaveError(null);
    };

    async function handleUpload(
        event: FormEvent<HTMLFormElement>,
    ) {
        event.preventDefault();

        if (operationRef.current) return;

        if (!file || !title.trim()) {
            setUploadMessage(
                "Chọn file PDF và nhập tiêu đề đề cương.",
            );
            return;
        }

        if (
            !file.name.toLowerCase().endsWith(".pdf")
        ) {
            setUploadMessage(
                "Vui lòng chọn file PDF.",
            );
            return;
        }

        operationRef.current = true;

        setUploading(true);
        setUploadMessage(null);
        setSyllabusError(null);

        try {
            const uploaded = await uploadSyllabus(
                file,
                title.trim(),
                subject.trim() || undefined,
            );

            clearGeneratedExam();

            setSelectedId(uploaded.document_id);

            setUploadMessage(
                `Đã tải đề cương lên (${uploaded.chunk_count} đoạn).`,
            );

            setFile(null);
            setTitle("");
            setSubject("");

            if (fileInputRef.current) {
                fileInputRef.current.value = "";
            }

            retrySyllabi();
        } catch (error) {
            setUploadMessage(
                getErrorMessage(
                    error,
                    "Không thể tải đề cương lên.",
                ),
            );
        } finally {
            operationRef.current = false;
            setUploading(false);
        }
    }

    async function handleGenerate(
        event: FormEvent<HTMLFormElement>,
    ) {
        event.preventDefault();

        if (
            operationRef.current ||
            loadingSyllabi ||
            !selectedSyllabus ||
            !topic.trim() ||
            !validCount
        ) {
            return;
        }

        if (
            draft &&
            !window.confirm(
                "Tạo bộ câu hỏi mới sẽ thay thế bộ câu hỏi chưa lưu hiện tại. Bạn có muốn tiếp tục không?",
            )
        ) {
            return;
        }

        operationRef.current = true;

        setGenerating(true);
        clearGeneratedExam();

        try {
            const ownerId =
                await getAiExamOwner();

            const generated =
                await generateSyllabusQuestions(
                    selectedSyllabus.document_id,
                    {
                        topic: topic.trim(),
                        question_count: questionCount,
                        difficulty,
                        language: "vi",
                    },
                );

            if (
                generated.status === "insufficient_context"
            ) {
                setGenerationMessage(
                    generated.message ||
                    "Đề cương chưa có đủ nội dung phù hợp cho chủ đề này.",
                );

                return;
            }

            const prepared = createAiExamDraft(
                generated,
                selectedSyllabus,
                ownerId,
            );

            setDraft(prepared);
        } catch (error) {
            setGenerationError(
                getErrorMessage(
                    error,
                    "Không thể tạo câu hỏi lúc này.",
                ),
            );
        } finally {
            operationRef.current = false;
            setGenerating(false);
        }
    }

    async function handleStartExam() {
        if (
            operationRef.current ||
            !draft
        ) {
            return;
        }

        operationRef.current = true;

        setSaving(true);
        setSaveError(null);

        try {
            const saved =
                await saveAiExam(draft);

            navigate(
                `/quiz/${encodeURIComponent(saved.exam_id)}`,
            );
        } catch (error) {
            setSaveError(
                getErrorMessage(
                    error,
                    "Không thể lưu đề thi AI.",
                ),
            );
        } finally {
            operationRef.current = false;
            setSaving(false);
        }
    }

    return (
        <div className="mx-auto min-h-[calc(100vh-4rem)] w-full max-w-5xl px-4 py-8 text-[var(--color-text)] sm:px-6">

            <header className="mb-7">
                <p className="text-sm font-medium uppercase tracking-[0.2em] text-[var(--color-primary)]">
                    Học tập với AI
                </p>

                <h1 className="mt-2 text-3xl font-semibold">
                    AI Practice
                </h1>

                <p className="mt-2 text-[var(--color-text-secondary)]">
                    Tạo đề luyện tập từ tài liệu học tập
                    và sử dụng chung hệ thống làm bài
                    của QuizPDF.
                </p>
            </header>

            <div className="grid gap-5 lg:grid-cols-[0.9fr_1.1fr]">

                <section
                    className={cardClassName}
                    aria-labelledby="syllabus-heading"
                >
                    <h2
                        id="syllabus-heading"
                        className="text-lg font-semibold"
                    >
                        Đề cương
                    </h2>

                    {loadingSyllabi ? (
                        <p
                            role="status"
                            className="mt-3 text-sm text-[var(--color-text-secondary)]"
                        >
                            Đang tải danh sách đề cương…
                        </p>
                    ) : syllabusError ? (
                        <div className="mt-3 space-y-3">
                            <p
                                role="alert"
                                className="text-sm text-[var(--color-danger)]"
                            >
                                {syllabusError}
                            </p>

                            <button
                                type="button"
                                disabled={busy}
                                onClick={retrySyllabi}
                                className={buttonClassName}
                            >
                                Thử lại
                            </button>
                        </div>
                    ) : syllabi.length === 0 ? (
                        <p className="mt-3 text-sm text-[var(--color-text-secondary)]">
                            Bạn chưa có đề cương.
                            Tải PDF lên bên dưới để bắt đầu.
                        </p>
                    ) : (
                        <label className="mt-4 block text-sm font-medium">
                            Chọn đề cương

                            <select
                                className={fieldClassName}
                                value={selectedId}
                                disabled={busy}
                                onChange={(event) => {
                                    if (
                                        draft &&
                                        !window.confirm(
                                            "Đổi đề cương sẽ bỏ bộ câu hỏi chưa lưu. Tiếp tục?",
                                        )
                                    ) {
                                        return;
                                    }

                                    setSelectedId(
                                        event.target.value,
                                    );

                                    clearGeneratedExam();
                                }}
                            >
                                {syllabi.map((document) => (
                                    <option
                                        key={document.document_id}
                                        value={document.document_id}
                                    >
                                        {document.title}

                                        {document.subject
                                            ? ` · ${document.subject}`
                                            : ""}
                                    </option>
                                ))}
                            </select>
                        </label>
                    )}

                    <form
                        className="mt-6 space-y-3 border-t border-[var(--color-border)] pt-5"
                        onSubmit={handleUpload}
                    >
                        <h3 className="font-medium">
                            Tải đề cương PDF
                        </h3>

                        <fieldset
                            disabled={busy}
                            className="space-y-3"
                        >
                            <label
                                className="block text-sm font-medium"
                                htmlFor="syllabus-title"
                            >
                                Tiêu đề

                                <input
                                    id="syllabus-title"
                                    className={fieldClassName}
                                    value={title}
                                    maxLength={300}
                                    required
                                    onChange={(event) =>
                                        setTitle(
                                            event.target.value,
                                        )
                                    }
                                />
                            </label>

                            <label
                                className="block text-sm font-medium"
                                htmlFor="syllabus-subject"
                            >
                                Môn học (không bắt buộc)

                                <input
                                    id="syllabus-subject"
                                    className={fieldClassName}
                                    value={subject}
                                    maxLength={200}
                                    onChange={(event) =>
                                        setSubject(
                                            event.target.value,
                                        )
                                    }
                                />
                            </label>

                            <label
                                className="block text-sm font-medium"
                                htmlFor="syllabus-pdf"
                            >
                                File PDF

                                <input
                                    ref={fileInputRef}
                                    id="syllabus-pdf"
                                    className={`${fieldClassName} file:mr-3 file:rounded-md file:border-0 file:bg-[var(--color-primary-light)] file:px-3 file:py-1`}
                                    type="file"
                                    accept="application/pdf,.pdf"
                                    required
                                    onChange={(event) => {
                                        const nextFile =
                                            event.target.files?.[0] ??
                                            null;

                                        setFile(nextFile);

                                        if (
                                            nextFile &&
                                            !title.trim()
                                        ) {
                                            setTitle(
                                                nextFile.name
                                                    .replace(
                                                        /\.pdf$/i,
                                                        "",
                                                    )
                                                    .slice(0, 300),
                                            );
                                        }
                                    }}
                                />
                            </label>

                            <p className="text-xs text-[var(--color-text-muted)]">
                                Sử dụng PDF có lớp văn bản.
                                Tài liệu scan chưa được hỗ trợ
                                trong luồng RAG.
                            </p>

                            {uploadMessage && (
                                <p
                                    role="status"
                                    className="text-sm text-[var(--color-text-secondary)]"
                                >
                                    {uploadMessage}
                                </p>
                            )}

                            <button
                                type="submit"
                                disabled={busy || !!draft}
                                className={buttonClassName}
                            >
                                {uploading
                                    ? "Đang tải và xử lý…"
                                    : "Tải đề cương lên"}
                            </button>
                        </fieldset>
                    </form>
                </section>

                <section
                    className={cardClassName}
                    aria-labelledby="generate-heading"
                >
                    <h2
                        id="generate-heading"
                        className="text-lg font-semibold"
                    >
                        Tạo câu hỏi ôn tập
                    </h2>

                    <form
                        className="mt-4 space-y-4"
                        onSubmit={handleGenerate}
                    >
                        <fieldset
                            disabled={busy}
                            className="space-y-4"
                        >
                            <label
                                className="block text-sm font-medium"
                                htmlFor="practice-topic"
                            >
                                Chủ đề

                                <input
                                    id="practice-topic"
                                    className={fieldClassName}
                                    value={topic}
                                    maxLength={300}
                                    required
                                    placeholder="Ví dụ: Minimax và alpha-beta pruning"
                                    onChange={(event) =>
                                        setTopic(
                                            event.target.value,
                                        )
                                    }
                                />
                            </label>

                            <div className="grid gap-3 sm:grid-cols-2">
                                <label
                                    className="block text-sm font-medium"
                                    htmlFor="practice-count"
                                >
                                    Số câu (1–10)

                                    <input
                                        id="practice-count"
                                        className={fieldClassName}
                                        type="number"
                                        min={1}
                                        max={10}
                                        step={1}
                                        required
                                        value={questionCount}
                                        onChange={(event) =>
                                            setQuestionCount(
                                                Number(
                                                    event.target.value,
                                                ),
                                            )
                                        }
                                    />
                                </label>

                                <label
                                    className="block text-sm font-medium"
                                    htmlFor="practice-difficulty"
                                >
                                    Độ khó

                                    <select
                                        id="practice-difficulty"
                                        className={fieldClassName}
                                        value={difficulty}
                                        onChange={(event) =>
                                            setDifficulty(
                                                event.target.value as Difficulty,
                                            )
                                        }
                                    >
                                        <option value="easy">
                                            Dễ
                                        </option>

                                        <option value="medium">
                                            Trung bình
                                        </option>

                                        <option value="hard">
                                            Khó
                                        </option>
                                    </select>
                                </label>
                            </div>

                            <button
                                type="submit"
                                disabled={
                                    busy ||
                                    loadingSyllabi ||
                                    !selectedSyllabus ||
                                    !topic.trim() ||
                                    !validCount
                                }
                                className={buttonClassName}
                            >
                                {generating
                                    ? "AI đang tạo câu hỏi…"
                                    : draft
                                        ? "Tạo bộ câu hỏi mới"
                                        : "Tạo câu hỏi"}
                            </button>
                        </fieldset>

                        {generationError && (
                            <p
                                role="alert"
                                className="text-sm text-[var(--color-danger)]"
                            >
                                {generationError}
                            </p>
                        )}
                    </form>

                    {generationMessage && (
                        <p
                            role="status"
                            className="mt-5 rounded-lg border border-[var(--color-warning)] bg-[var(--color-warning-light)] p-4 text-sm"
                        >
                            {generationMessage}
                        </p>
                    )}

                    {generating && (
                        <div
                            role="status"
                            className="mt-5 rounded-lg border border-[var(--color-border)] p-4"
                        >
                            <div className="flex items-center gap-3">
                                <span className="h-5 w-5 animate-spin rounded-full border-2 border-[var(--color-primary)] border-t-transparent" />

                                <span className="text-sm font-medium">
                                    Đang truy xuất tài liệu và sinh câu hỏi…
                                </span>
                            </div>
                        </div>
                    )}
                </section>
            </div>

            {draft && (
                <section
                    className={`${cardClassName} mt-7`}
                    aria-labelledby="generated-exam-heading"
                >
                    <p className="text-xs font-semibold uppercase tracking-widest text-[var(--color-primary)]">
                        Đề luyện tập đã sẵn sàng
                    </p>

                    <h2
                        id="generated-exam-heading"
                        className="mt-2 text-xl font-semibold"
                    >
                        {draft.exam.name}
                    </h2>

                    <p className="mt-2 text-sm text-[var(--color-text-secondary)]">
                        {draft.questions.length} câu hỏi
                        {" · "}
                        {draft.exam.subject}
                    </p>

                    <div className="mt-4 space-y-2 rounded-lg border border-[var(--color-border)] p-4 text-sm">
                        <p>
                            <strong>Đề cương: </strong>
                            {draft.exam.extra.rag_v1.document_title}
                        </p>

                        <p>
                            <strong>Chủ đề: </strong>
                            {draft.exam.extra.rag_v1.topic}
                        </p>

                        <p className="text-[var(--color-text-secondary)]">
                            Đáp án và giải thích sẽ được
                            hiển thị theo chế độ làm bài
                            mà bạn lựa chọn.
                        </p>
                    </div>

                    <p className="mt-4 text-xs text-[var(--color-text-muted)]">
                        Bộ đề sẽ được lưu vào thư viện.
                        Bạn có thể bật hoặc tắt lưu tiến trình
                        học tập trong bước thiết lập tiếp theo.
                    </p>

                    {saveError && (
                        <p
                            role="alert"
                            className="mt-4 text-sm text-[var(--color-danger)]"
                        >
                            {saveError}
                        </p>
                    )}

                    <div className="mt-5 flex flex-wrap gap-3">
                        <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                                void handleStartExam();
                            }}
                            className={buttonClassName}
                        >
                            {saving
                                ? "Đang lưu đề…"
                                : saveError
                                    ? "Thử lưu lại và làm bài"
                                    : `Lưu đề và làm bài (${draft.questions.length} câu)`}
                        </button>

                        <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                                if (
                                    window.confirm(
                                        "Bỏ bộ câu hỏi chưa lưu?",
                                    )
                                ) {
                                    clearGeneratedExam();
                                }
                            }}
                            className="rounded-lg border border-[var(--color-border)] px-4 py-2.5 text-sm font-medium hover:bg-[var(--color-surface-hover)] disabled:opacity-50"
                        >
                            Bỏ bộ đề
                        </button>
                    </div>
                </section>
            )}
        </div>
    );
}