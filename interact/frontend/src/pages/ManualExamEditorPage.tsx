import { userErrorMessage } from "../utils/userMessages";
import {
    useEffect,
    useRef,
    useState,
} from "react";

import {
    Link,
    useNavigate,
    useParams,
} from "react-router-dom";

import { useAuth } from "../contexts/AuthContext";
import { getExam } from "../services/api";

import {
    QuestionContent,
} from "../components/quiz/QuestionContent";

import {
    SourceFidelityView,
} from "../components/quiz/SourceFidelityView";

import {
    blankOptions,
    buildManualExamBundle,
    createManualQuestions,
    mergeManualQuestions,
    newManualQuestion,
    numberManualQuestions,
    orderManualQuestions,
    saveManualExam,
    splitGroupedStatements,
    splitManualQuestion,
    validateManualExam,
    type ManualExamBundle,
    type ManualQuestion,
} from "../services/manualExam";

import type {
    Exam,
    QuestionType,
} from "../types/types";

const field =
    "w-full rounded-lg border border-[var(--color-border)] " +
    "bg-[var(--color-bg)] px-3 py-2 " +
    "text-[var(--color-text)] outline-none " +
    "focus:border-[var(--color-primary)]";

const panel =
    "rounded-xl border border-[var(--color-border)] " +
    "bg-[var(--color-surface)] p-4 sm:p-5";

const button =
    "rounded-lg border border-[var(--color-border)] " +
    "px-3 py-2 text-sm font-medium " +
    "hover:bg-[var(--color-surface-hover)] " +
    "disabled:cursor-not-allowed disabled:opacity-40";

const primary =
    "rounded-lg bg-[var(--color-primary)] " +
    "px-4 py-2.5 text-sm font-semibold text-white " +
    "hover:opacity-90 disabled:opacity-50";

const typeLabels: Record<QuestionType, string> = {
    mcp: "Trắc nghiệm",
    fill_in: "Trả lời ngắn",
    true_false_ng: "Đúng / Sai / Không có thông tin",
    matching: "Nối cặp",
};

function messageOf(error: unknown): string {
    return userErrorMessage(error, "Chưa thể thực hiện thao tác này.");
}

export function ManualExamEditorPage() {
    const { examId } = useParams<{
        examId: string;
    }>();

    const { user } = useAuth();

    if (!examId || !user) {
        return (
            <p role="alert" className="p-6">
                Không tìm thấy đề hoặc tài khoản.
            </p>
        );
    }

    return (
        <ManualExamLoader
            key={`${user.id}:${examId}`}
            examId={examId}
            ownerId={user.id}
        />
    );
}

function ManualExamLoader({
                              examId,
                              ownerId,
                          }: {
    examId: string;
    ownerId: string;
}) {
    const [exam, setExam] =
        useState<Exam | null>(null);

    const [error, setError] =
        useState("");

    const [retry, setRetry] =
        useState(0);

    useEffect(() => {
        let active = true;

        void getExam(examId)
            .then((result) => {
                if (active) {
                    setExam(result);
                }
            })
            .catch((cause: unknown) => {
                if (active) {
                    setError(messageOf(cause));
                }
            });

        return () => {
            active = false;
        };
    }, [examId, retry]);

    if (error) {
        return (
            <div className="mx-auto max-w-3xl p-6">
                <p
                    role="alert"
                    className="text-[var(--color-danger)]"
                >
                    {error}
                </p>

                <button
                    type="button"
                    className={`${button} mt-4`}
                    onClick={() => {
                        setError("");
                        setRetry((value) => value + 1);
                    }}
                >
                    Thử lại
                </button>
            </div>
        );
    }

    if (!exam) {
        return (
            <p
                role="status"
                className="p-8 text-center"
            >
                Đang tải đề cần chỉnh sửa...
            </p>
        );
    }

    return (
        <ManualExamEditor
            exam={exam}
            ownerId={ownerId}
        />
    );
}

function ManualExamEditor({
                              exam,
                              ownerId,
                          }: {
    exam: Exam;
    ownerId: string;
}) {
    const navigate = useNavigate();

    const [title, setTitle] = useState(
        `${exam.title} — Bản chỉnh sửa`
            .slice(0, 120),
    );

    const [context, setContext] = useState(
        exam.document_context ?? "",
    );

    const [questions, setQuestions] = useState(
        () => createManualQuestions(exam),
    );

    const [selectedId, setSelectedId] =
        useState("");

    const [error, setError] =
        useState("");

    const [saving, setSaving] =
        useState(false);

    const [pending, setPending] =
        useState<ManualExamBundle | null>(null);

    const [showValidation, setShowValidation] =
        useState(false);

    const bodyRef =
        useRef<HTMLTextAreaElement>(null);

    const savingRef =
        useRef(false);

    const ordered =
        orderManualQuestions(questions);

    const numbered =
        numberManualQuestions(questions);

    const current =
        ordered.find(
            (question) =>
                question.id === selectedId,
        ) ?? ordered[0];

    const currentIndex =
        ordered.findIndex(
            (question) =>
                question.id === current?.id,
        );

    const previous =
        ordered[currentIndex - 1];

    const next =
        ordered[currentIndex + 1];

    const validation = validateManualExam(
        title,
        context,
        questions,
    );

    const locked =
        saving || pending !== null;

    const unreviewed = questions.filter(
        (question) =>
            question.needsReview &&
            !question.confirmed,
    ).length;

    const selectedLabel =
        numbered.find(
            (item) =>
                item.question.id === current?.id,
        )?.label;

    function updateQuestion(
        patch: Partial<ManualQuestion>,
    ) {
        if (!current || locked) return;

        setQuestions(
            (items) =>
                items.map(
                    (item) =>
                        item.id === current.id
                            ? { ...item, ...patch }
                            : item,
                ),
        );
    }

    function updateOption(
        index: number,
        patch: Partial<
            ManualQuestion["options"][number]
        >,
    ) {
        if (!current) return;

        const options = current.options.map(
            (option, optionIndex) => {
                if (index === optionIndex) {
                    return {
                        ...option,
                        ...patch,
                    };
                }

                if (
                    patch.correct === true &&
                    !current.multipleChoice
                ) {
                    return {
                        ...option,
                        correct: false,
                    };
                }

                return option;
            },
        );

        updateQuestion({ options });
    }

    function changeType(
        type: QuestionType,
    ) {
        if (!current || current.type === type) {
            return;
        }

        if (
            !window.confirm(
                "Đổi dạng câu hỏi sẽ đặt lại đáp án hiện tại. Tiếp tục?",
            )
        ) {
            return;
        }

        updateQuestion({
            type,
            multipleChoice: false,
            options: blankOptions(),
            shortAnswers: "",
            trueFalseAnswer: "",
            matches: [],
            explanation: "",
        });
    }

    function addQuestion() {
        if (locked) return;

        const created = newManualQuestion(
            current?.section ?? 1,
        );

        setQuestions(
            (items) => [...items, created],
        );

        setSelectedId(created.id);
    }

    function removeQuestion() {
        if (!current || locked) return;

        if (
            !window.confirm(
                "Xóa câu này khỏi bản chỉnh sửa? Đề gốc vẫn được giữ nguyên.",
            )
        ) {
            return;
        }

        const remaining = ordered.filter(
            (item) =>
                item.id !== current.id,
        );

        setQuestions(remaining);

        setSelectedId(
            remaining[
                Math.min(
                    currentIndex,
                    remaining.length - 1,
                )
                ]?.id ?? "",
        );
    }

    function moveQuestion(
        offset: -1 | 1,
    ) {
        if (!current || locked) return;

        const target =
            currentIndex + offset;

        const other =
            ordered[target];

        if (
            !other ||
            other.section !== current.section
        ) {
            return;
        }

        const updated = [...ordered];

        [
            updated[currentIndex],
            updated[target],
        ] = [
            updated[target],
            updated[currentIndex],
        ];

        setQuestions(updated);
    }

    function splitAtCursor() {
        if (!current || locked) return;

        setError("");

        try {
            const position =
                bodyRef.current?.selectionStart ?? -1;

            const [first, second] =
                splitManualQuestion(
                    current,
                    position,
                );

            if (
                !window.confirm(
                    "Tách thành hai câu? Phương án hiện tại được giữ ở câu đầu, nhưng đáp án và giải thích sẽ được đặt lại để bạn kiểm tra.",
                )
            ) {
                return;
            }

            const updated = [...ordered];

            updated.splice(
                currentIndex,
                1,
                first,
                second,
            );

            setQuestions(updated);
            setSelectedId(second.id);
        } catch (cause) {
            setError(messageOf(cause));
        }
    }

    function mergeWithNext() {
        if (
            !current ||
            !next ||
            locked ||
            next.section !== current.section
        ) {
            return;
        }

        if (
            !window.confirm(
                "Gộp câu hiện tại với câu tiếp theo? Nội dung được ghép thành văn bản; bạn cần thiết lập lại phương án và đáp án.",
            )
        ) {
            return;
        }

        const merged =
            mergeManualQuestions(
                current,
                next,
            );

        const updated = [...ordered];

        updated.splice(
            currentIndex,
            2,
            merged,
        );

        setQuestions(updated);
        setSelectedId(merged.id);
    }

    function separateStatements() {
        if (!current || locked) return;

        if (
            !window.confirm(
                "Mỗi mệnh đề sẽ trở thành một câu Đúng/Sai độc lập. Cách tính điểm sẽ thay đổi theo số câu mới. Tiếp tục?",
            )
        ) {
            return;
        }

        try {
            const separated =
                splitGroupedStatements(current);

            const updated = [...ordered];

            updated.splice(
                currentIndex,
                1,
                ...separated,
            );

            setQuestions(updated);

            setSelectedId(
                separated[0].id,
            );
        } catch (cause) {
            setError(messageOf(cause));
        }
    }

    async function handleSave() {
        if (savingRef.current) return;

        setError("");
        setShowValidation(true);

        if (!pending && validation.length) {
            return;
        }

        let bundle = pending;

        if (!bundle) {
            try {
                bundle = buildManualExamBundle(
                    exam,
                    ownerId,
                    title,
                    context,
                    questions,
                );
            } catch (cause) {
                setError(messageOf(cause));
                return;
            }
        }

        savingRef.current = true;

        setSaving(true);
        setPending(bundle);

        try {
            const savedId =
                await saveManualExam(bundle);

            navigate(
                `/exams/${encodeURIComponent(savedId)}`,
                { replace: true },
            );
        } catch (cause) {
            setError(messageOf(cause));
        } finally {
            savingRef.current = false;
            setSaving(false);
        }
    }

    return (
        <div className="mx-auto max-w-7xl space-y-5 px-4 py-8 text-[var(--color-text)] sm:px-6">

            <header className="flex flex-wrap items-start justify-between gap-4">

                <div>
                    <Link
                        to={`/exams/${encodeURIComponent(exam.id)}`}
                        className="text-sm text-[var(--color-primary)]"
                    >
                        ← Xem đề gốc
                    </Link>

                    <h1 className="mt-2 text-2xl font-bold">
                        Chỉnh sửa câu hỏi
                    </h1>

                    <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                        Điều chỉnh nội dung, cấu trúc
                        và đáp án mà không cần tải lại tài liệu.
                    </p>
                </div>

                <button
                    type="button"
                    disabled={saving}
                    onClick={() => {
                        void handleSave();
                    }}
                    className={primary}
                >
                    {saving
                        ? "Đang lưu..."
                        : pending
                            ? "Thử lưu lại"
                            : "Lưu bản chỉnh sửa"}
                </button>
            </header>

            <div className="rounded-xl border border-[var(--color-border)] p-4 text-sm text-[var(--color-text-secondary)]">
                Bản chỉnh sửa được lưu thành đề mới.
                Đề gốc, ảnh PDF và lịch sử làm bài
                trước đây không bị thay đổi.
                Phiên bản mới chỉ hỗ trợ nội dung văn bản;
                hãy đối chiếu kỹ các câu phụ thuộc hình ảnh.
            </div>

            {pending && !saving && (
                <div className={panel}>
                    <p role="alert">
                        Chưa xác nhận được kết quả lưu.
                        Bản dữ liệu hiện tại được giữ nguyên
                        để tránh tạo trùng đề khi thử lại.
                    </p>

                    <button
                        type="button"
                        className={`${button} mt-3`}
                        onClick={() => {
                            if (
                                window.confirm(
                                    "Bản đề có thể đã được lưu. Hãy kiểm tra thư viện trước khi bỏ lần lưu này. Bạn có chắc muốn tiếp tục chỉnh sửa?",
                                )
                            ) {
                                setPending(null);
                                setError("");
                            }
                        }}
                    >
                        Bỏ lần lưu và tiếp tục chỉnh sửa
                    </button>
                </div>
            )}

            {error && (
                <p
                    role="alert"
                    className="rounded-lg border border-[var(--color-danger)] p-3 text-sm text-[var(--color-danger)]"
                >
                    {error}
                </p>
            )}

            {showValidation &&
                validation.length > 0 && (
                    <section
                        className="rounded-xl border border-[var(--color-danger)] p-4"
                        role="alert"
                    >
                        <h2 className="font-semibold text-[var(--color-danger)]">
                            Cần xử lý {validation.length} vấn đề
                        </h2>

                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
                            {validation.slice(0, 20).map(
                                (problem, index) => (
                                    <li key={index}>
                                        {problem}
                                    </li>
                                ),
                            )}
                        </ul>

                        {validation.length > 20 && (
                            <p className="mt-2 text-sm">
                                Còn {validation.length - 20} vấn đề khác.
                            </p>
                        )}
                    </section>
                )}

            <fieldset
                disabled={locked}
                className={`${panel} space-y-3 disabled:opacity-70`}
            >
                <label className="block space-y-1 text-sm font-medium">
                    <span>Tên đề chỉnh sửa</span>

                    <input
                        className={field}
                        value={title}
                        maxLength={120}
                        onChange={(event) =>
                            setTitle(event.target.value)
                        }
                    />
                </label>

                <details>
                    <summary className="cursor-pointer font-medium">
                        Dữ kiện chung của đề
                    </summary>

                    <textarea
                        className={`${field} mt-3`}
                        rows={5}
                        value={context}
                        onChange={(event) =>
                            setContext(event.target.value)
                        }
                    />
                </details>
            </fieldset>

            <div className="grid items-start gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">

                <aside className={`${panel} space-y-3 lg:sticky lg:top-20`}>

                    <div className="flex items-center justify-between gap-2">
                        <h2 className="font-semibold">
                            Danh sách câu
                        </h2>

                        <span className="text-sm text-[var(--color-text-muted)]">
                            {questions.length}
                        </span>
                    </div>

                    <p className="text-xs text-[var(--color-text-secondary)]">
                        {unreviewed} câu chưa xác nhận rà soát
                    </p>

                    <button
                        type="button"
                        className={`${button} w-full`}
                        onClick={addQuestion}
                        disabled={locked}
                    >
                        + Thêm câu hỏi
                    </button>

                    <div className="max-h-[65vh] space-y-1 overflow-y-auto">
                        {numbered.map(
                            ({ question, label }, index) => (
                                <div key={question.id}>
                                    {(index === 0 ||
                                        numbered[index - 1]
                                            .question.section !==
                                        question.section) && (
                                        <p className="mb-1 mt-3 text-xs font-bold uppercase text-[var(--color-primary)]">
                                            Phần {question.section}
                                        </p>
                                    )}

                                    <button
                                        type="button"
                                        onClick={() =>
                                            setSelectedId(question.id)
                                        }
                                        aria-pressed={
                                            current?.id === question.id
                                        }
                                        className={`w-full rounded-lg border p-2.5 text-left ${
                                            current?.id === question.id
                                                ? "border-[var(--color-primary)] bg-[var(--color-primary-light)]"
                                                : "border-transparent hover:bg-[var(--color-surface-hover)]"
                                        }`}
                                    >
                                        <div className="flex items-center justify-between gap-2">
                                            <span className="text-xs font-semibold">
                                                {label}
                                            </span>

                                            {question.needsReview &&
                                                !question.confirmed && (
                                                    <span className="text-xs text-[var(--color-warning)]">
                                                        !
                                                    </span>
                                                )}
                                        </div>

                                        <p className="mt-1 line-clamp-2 text-xs text-[var(--color-text-secondary)]">
                                            {question.body ||
                                                "Câu hỏi mới"}
                                        </p>
                                    </button>
                                </div>
                            ),
                        )}
                    </div>
                </aside>

                {!current ? (
                    <section className={panel}>
                        <p>Đề chưa có câu hỏi.</p>

                        <button
                            type="button"
                            disabled={locked}
                            onClick={addQuestion}
                            className={`${primary} mt-3`}
                        >
                            Thêm câu đầu tiên
                        </button>
                    </section>
                ) : (
                    <div className="min-w-0 space-y-5">

                        <fieldset
                            disabled={locked}
                            className={`${panel} space-y-5 disabled:opacity-70`}
                        >

                            <div className="flex flex-wrap items-center justify-between gap-3">

                                <h2 className="text-lg font-semibold">
                                    {selectedLabel}
                                </h2>

                                <div className="flex flex-wrap gap-2">
                                    <button
                                        type="button"
                                        className={button}
                                        disabled={
                                            !previous ||
                                            previous.section !== current.section
                                        }
                                        onClick={() =>
                                            moveQuestion(-1)
                                        }
                                    >
                                        ↑ Lên
                                    </button>

                                    <button
                                        type="button"
                                        className={button}
                                        disabled={
                                            !next ||
                                            next.section !== current.section
                                        }
                                        onClick={() =>
                                            moveQuestion(1)
                                        }
                                    >
                                        ↓ Xuống
                                    </button>

                                    <button
                                        type="button"
                                        className={`${button} text-[var(--color-danger)]`}
                                        onClick={removeQuestion}
                                    >
                                        Xóa câu
                                    </button>
                                </div>
                            </div>

                            <div className="grid gap-3 sm:grid-cols-2">

                                <label className="space-y-1 text-sm font-medium">
                                    <span>Phần thi</span>

                                    <input
                                        type="number"
                                        min={1}
                                        max={100}
                                        className={field}
                                        value={current.section}
                                        onChange={(event) => {
                                            const value =
                                                Number(event.target.value);

                                            if (
                                                Number.isInteger(value) &&
                                                value >= 1 &&
                                                value <= 100
                                            ) {
                                                updateQuestion({
                                                    section: value,
                                                });
                                            }
                                        }}
                                    />
                                </label>

                                <label className="space-y-1 text-sm font-medium">
                                    <span>Dạng câu hỏi</span>

                                    <select
                                        className={field}
                                        value={current.type}
                                        onChange={(event) =>
                                            changeType(
                                                event.target.value as QuestionType,
                                            )
                                        }
                                    >
                                        {Object.entries(typeLabels).map(
                                            ([value, label]) => (
                                                <option
                                                    key={value}
                                                    value={value}
                                                >
                                                    {label}
                                                </option>
                                            ),
                                        )}
                                    </select>
                                </label>
                            </div>

                            <p className="text-xs text-[var(--color-text-muted)]">
                                Câu hỏi được sắp theo số phần,
                                sau đó tự đánh số lại từ 1
                                trong từng phần.
                            </p>

                            <label className="block space-y-2 text-sm font-medium">

                                <span>Nội dung câu hỏi</span>

                                <textarea
                                    key={current.id}
                                    ref={bodyRef}
                                    className={field}
                                    rows={9}
                                    value={current.body}
                                    onChange={(event) =>
                                        updateQuestion({
                                            body: event.target.value,
                                        })
                                    }
                                />
                            </label>

                            <div className="flex flex-wrap gap-2">

                                <button
                                    type="button"
                                    className={button}
                                    onClick={splitAtCursor}
                                >
                                    Tách tại con trỏ
                                </button>

                                <button
                                    type="button"
                                    className={button}
                                    disabled={
                                        !next ||
                                        next.section !== current.section
                                    }
                                    onClick={mergeWithNext}
                                >
                                    Gộp với câu sau
                                </button>

                                {Boolean(
                                    current.source?.statements?.length,
                                ) && (
                                    <button
                                        type="button"
                                        className={button}
                                        onClick={separateStatements}
                                    >
                                        Tách các mệnh đề Đúng/Sai
                                    </button>
                                )}
                            </div>

                            <p className="text-xs text-[var(--color-text-muted)]">
                                Muốn tách câu bị nhận diện nhầm,
                                hãy đặt con trỏ ngay trước nội dung
                                câu tiếp theo rồi chọn
                                Tách tại con trỏ.
                            </p>

                            {current.type === "mcp" && (
                                <section className="space-y-3">

                                    <h3 className="font-semibold">
                                        Phương án và đáp án
                                    </h3>

                                    <label className="flex items-center gap-2 text-sm">
                                        <input
                                            type="checkbox"
                                            checked={current.multipleChoice}
                                            onChange={(event) =>
                                                updateQuestion({
                                                    multipleChoice:
                                                    event.target.checked,

                                                    options:
                                                        event.target.checked
                                                            ? current.options
                                                            : current.options.map(
                                                                (option) => ({
                                                                    ...option,
                                                                    correct: false,
                                                                }),
                                                            ),
                                                })
                                            }
                                        />

                                        Cho phép chọn nhiều đáp án
                                    </label>

                                    {current.options.map(
                                        (option, index) => (
                                            <div
                                                key={index}
                                                className="flex items-start gap-2"
                                            >
                                                <label className="flex shrink-0 items-center gap-2 pt-3">
                                                    <input
                                                        type="checkbox"
                                                        aria-label={
                                                            `Phương án ${String.fromCharCode(65 + index)} đúng`
                                                        }
                                                        checked={option.correct}
                                                        onChange={(event) =>
                                                            updateOption(
                                                                index,
                                                                {
                                                                    correct:
                                                                    event.target.checked,
                                                                },
                                                            )
                                                        }
                                                    />

                                                    <strong>
                                                        {String.fromCharCode(65 + index)}.
                                                    </strong>
                                                </label>

                                                <textarea
                                                    aria-label={
                                                        `Nội dung phương án ${String.fromCharCode(65 + index)}`
                                                    }
                                                    rows={2}
                                                    value={option.content}
                                                    className={field}
                                                    onChange={(event) =>
                                                        updateOption(
                                                            index,
                                                            {
                                                                content:
                                                                event.target.value,
                                                            },
                                                        )
                                                    }
                                                />

                                                <button
                                                    type="button"
                                                    className={button}
                                                    disabled={
                                                        current.options.length <= 2
                                                    }
                                                    onClick={() =>
                                                        updateQuestion({
                                                            options:
                                                                current.options.filter(
                                                                    (_, i) =>
                                                                        i !== index,
                                                                ),
                                                        })
                                                    }
                                                >
                                                    Xóa
                                                </button>
                                            </div>
                                        ),
                                    )}

                                    <button
                                        type="button"
                                        className={button}
                                        disabled={
                                            current.options.length >= 12
                                        }
                                        onClick={() =>
                                            updateQuestion({
                                                options: [
                                                    ...current.options,
                                                    {
                                                        content: "",
                                                        correct: false,
                                                    },
                                                ],
                                            })
                                        }
                                    >
                                        + Thêm phương án
                                    </button>

                                    <p className="text-xs text-[var(--color-text-muted)]">
                                        Đánh dấu phương án đúng.
                                        Nếu chưa biết đáp án,
                                        để trống tất cả ô chọn;
                                        câu sẽ không được chấm điểm.
                                    </p>
                                </section>
                            )}

                            {current.type === "fill_in" && (
                                <label className="block space-y-2 text-sm font-medium">

                                    <span>
                                        Đáp án được chấp nhận
                                    </span>

                                    <textarea
                                        className={field}
                                        rows={4}
                                        placeholder="Mỗi đáp án trên một dòng"
                                        value={current.shortAnswers}
                                        onChange={(event) =>
                                            updateQuestion({
                                                shortAnswers:
                                                event.target.value,
                                            })
                                        }
                                    />

                                    <span className="text-xs text-[var(--color-text-muted)]">
                                        Mỗi dòng là một đáp án hợp lệ.
                                        Bỏ trống nếu chưa xác định được.
                                    </span>
                                </label>
                            )}

                            {current.type === "true_false_ng" && (
                                <label className="block space-y-2 text-sm font-medium">

                                    <span>Đáp án đúng</span>

                                    <select
                                        className={field}
                                        value={current.trueFalseAnswer}
                                        onChange={(event) =>
                                            updateQuestion({
                                                trueFalseAnswer:
                                                event.target.value,
                                            })
                                        }
                                    >
                                        <option value="">
                                            Chưa xác định
                                        </option>

                                        <option value="true">
                                            Đúng
                                        </option>

                                        <option value="false">
                                            Sai
                                        </option>

                                        <option value="ng">
                                            Không có thông tin
                                        </option>
                                    </select>
                                </label>
                            )}

                            {current.type === "matching" && (
                                <section className="space-y-3">

                                    <h3 className="font-semibold">
                                        Các cặp nối
                                    </h3>

                                    {current.matches.map(
                                        (match, index) => (
                                            <div
                                                key={index}
                                                className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]"
                                            >
                                                <textarea
                                                    rows={2}
                                                    className={field}
                                                    aria-label={`Mô tả cặp ${index + 1}`}
                                                    placeholder="Mô tả"
                                                    value={match.description}
                                                    onChange={(event) =>
                                                        updateQuestion({
                                                            matches:
                                                                current.matches.map(
                                                                    (item, i) =>
                                                                        i === index
                                                                            ? {
                                                                                ...item,
                                                                                description:
                                                                                event.target.value,
                                                                            }
                                                                            : item,
                                                                ),
                                                        })
                                                    }
                                                />

                                                <textarea
                                                    rows={2}
                                                    className={field}
                                                    aria-label={`Đáp án cặp ${index + 1}`}
                                                    placeholder="Đáp án"
                                                    value={match.answer}
                                                    onChange={(event) =>
                                                        updateQuestion({
                                                            matches:
                                                                current.matches.map(
                                                                    (item, i) =>
                                                                        i === index
                                                                            ? {
                                                                                ...item,
                                                                                answer:
                                                                                event.target.value,
                                                                            }
                                                                            : item,
                                                                ),
                                                        })
                                                    }
                                                />

                                                <button
                                                    type="button"
                                                    className={button}
                                                    onClick={() =>
                                                        updateQuestion({
                                                            matches:
                                                                current.matches.filter(
                                                                    (_, i) =>
                                                                        i !== index,
                                                                ),
                                                        })
                                                    }
                                                >
                                                    Xóa
                                                </button>
                                            </div>
                                        ),
                                    )}

                                    <button
                                        type="button"
                                        className={button}
                                        onClick={() =>
                                            updateQuestion({
                                                matches: [
                                                    ...current.matches,
                                                    {
                                                        description: "",
                                                        answer: "",
                                                    },
                                                ],
                                            })
                                        }
                                    >
                                        + Thêm cặp nối
                                    </button>

                                    <p className="text-xs text-[var(--color-text-muted)]">
                                        Để trống mô tả nếu muốn thêm
                                        một phương án gây nhiễu.
                                    </p>
                                </section>
                            )}

                            <label className="block space-y-2 text-sm font-medium">

                                <span>
                                    Giải thích đáp án
                                    (không bắt buộc)
                                </span>

                                <textarea
                                    rows={4}
                                    className={field}
                                    value={current.explanation}
                                    onChange={(event) =>
                                        updateQuestion({
                                            explanation:
                                            event.target.value,
                                        })
                                    }
                                />
                            </label>

                            {current.needsReview && (
                                <div className="rounded-xl border border-[var(--color-warning)] p-4">

                                    <p className="text-sm font-medium">
                                        Câu này cần rà soát thủ công
                                    </p>

                                    <p className="mt-2 text-sm text-[var(--color-text-secondary)]">
                                        Hãy xác minh đầy đủ nội dung,
                                        công thức, phương án và đáp án.
                                        Nếu đề phụ thuộc hình ảnh,
                                        cần chuyển đủ thông tin cần thiết
                                        thành văn bản trước khi lưu.
                                    </p>

                                    <label className="mt-3 flex items-start gap-2 text-sm">
                                        <input
                                            type="checkbox"
                                            className="mt-1"
                                            checked={current.confirmed}
                                            onChange={(event) =>
                                                updateQuestion({
                                                    confirmed:
                                                    event.target.checked,
                                                })
                                            }
                                        />

                                        Tôi đã đối chiếu và xác nhận
                                        câu hỏi có thể sử dụng độc lập
                                        dưới dạng văn bản.
                                    </label>
                                </div>
                            )}
                        </fieldset>

                        <section className={panel}>

                            <h3 className="mb-3 font-semibold">
                                Xem trước nội dung
                            </h3>

                            <QuestionContent
                                content={
                                    current.body ||
                                    "Chưa nhập nội dung."
                                }
                            />

                            {current.type === "mcp" && (
                                <div className="mt-4 space-y-2">
                                    {current.options.map(
                                        (option, index) => (
                                            <div
                                                key={index}
                                                className={`flex gap-2 rounded-lg border p-3 text-sm ${
                                                    option.correct
                                                        ? "border-[var(--color-success)]"
                                                        : "border-[var(--color-border)]"
                                                }`}
                                            >
                                                <strong>
                                                    {String.fromCharCode(65 + index)}.
                                                </strong>

                                                <QuestionContent
                                                    content={
                                                        option.content ||
                                                        "Chưa nhập phương án"
                                                    }
                                                />
                                            </div>
                                        ),
                                    )}
                                </div>
                            )}
                        </section>

                        {current.source && (
                            <details className={panel}>

                                <summary className="cursor-pointer font-semibold">
                                    Đối chiếu câu hỏi gốc
                                </summary>

                                <div className="mt-4 space-y-3">

                                    <QuestionContent
                                        content={
                                            current.source.question
                                        }
                                        inlineImages={
                                            current.source.inline_images
                                        }
                                    />

                                    {current.source.options?.map(
                                        (option, index) => (
                                            <div
                                                key={`${option.label}-${index}`}
                                                className="flex gap-2 text-sm"
                                            >
                                                <strong>
                                                    {option.label}.
                                                </strong>

                                                <QuestionContent
                                                    content={option.content}
                                                    inlineImages={
                                                        current.source?.inline_images
                                                    }
                                                />
                                            </div>
                                        ),
                                    )}

                                    {current.source.statements?.map(
                                        (statement) => (
                                            <div
                                                key={statement.label}
                                                className="flex gap-2 text-sm"
                                            >
                                                <strong>
                                                    {statement.label})
                                                </strong>

                                                <QuestionContent
                                                    content={statement.content}
                                                    inlineImages={
                                                        current.source?.inline_images
                                                    }
                                                />
                                            </div>
                                        ),
                                    )}

                                    <SourceFidelityView
                                        key={current.source.question_record_id ??
                                            current.id}
                                        question={current.source}
                                    />

                                    <Link
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        to={`/exams/${encodeURIComponent(exam.id)}`}
                                        className="text-sm text-[var(--color-primary)]"
                                    >
                                        Mở toàn bộ đề gốc
                                    </Link>
                                </div>
                            </details>
                        )}
                    </div>
                )}
            </div>

            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border)] pt-4">

                <p className="text-sm text-[var(--color-text-secondary)]">
                    {questions.length} câu hỏi
                    {" · "}
                    {validation.length
                        ? `${validation.length} vấn đề cần xử lý`
                        : "Sẵn sàng lưu"}
                </p>

                <button
                    type="button"
                    disabled={saving}
                    onClick={() => {
                        void handleSave();
                    }}
                    className={primary}
                >
                    {saving
                        ? "Đang lưu..."
                        : pending
                            ? "Thử lưu lại"
                            : "Lưu bản chỉnh sửa"}
                </button>
            </footer>
        </div>
    );
}