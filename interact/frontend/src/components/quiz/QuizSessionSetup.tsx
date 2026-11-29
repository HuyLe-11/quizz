import { userErrorMessage } from "../../utils/userMessages";
import {
    useEffect,
    useRef,
    useState,
    type ReactNode,
} from "react";

import type {
    Exam,
    QuizSessionSettings,
} from "../../types/types";

import { randomQuestionIds } from "../../utils/quizSession";
import { renameExam } from "../../services/api";

interface Props {
    exam: Exam;
    onStart: (
        settings: QuizSessionSettings,
        title: string,
    ) => void;
    onCancel: () => void;
}

const panel =
    "rounded-2xl border border-[var(--color-border)] p-4 sm:p-5";

const secondaryButton =
    "rounded-xl border border-[var(--color-border)] " +
    "bg-[var(--color-surface)] px-4 py-2.5 font-medium " +
    "hover:bg-[var(--color-surface-hover)]";

const primaryButton =
    "rounded-xl bg-[var(--color-primary)] px-5 py-3 " +
    "font-semibold text-white hover:bg-[var(--color-primary-hover)] " +
    "disabled:cursor-not-allowed disabled:opacity-50";

const numberInput =
    "w-full rounded-xl border border-[var(--color-border)] " +
    "bg-[var(--color-bg)] px-3 py-2.5 outline-none " +
    "focus:border-[var(--color-primary)]";

function Switch({
                    checked,
                    onChange,
                    label,
                }: {
    checked: boolean;
    onChange: (value: boolean) => void;
    label: string;
}) {
    return (
        <button
            type="button"
            role="switch"
            aria-label={label}
            aria-checked={checked}
            onClick={() => onChange(!checked)}
            className={`relative h-7 w-12 shrink-0 rounded-full transition-colors ${
                checked
                    ? "bg-[var(--color-primary)]"
                    : "bg-slate-300 dark:bg-slate-600"
            }`}
        >
            <span
                className={`absolute left-1 top-1 h-5 w-5 rounded-full bg-white shadow transition-transform ${
                    checked ? "translate-x-5" : ""
                }`}
            />
        </button>
    );
}

function ChoiceCard({
                        selected,
                        title,
                        description,
                        onClick,
                    }: {
    selected: boolean;
    title: string;
    description: string;
    onClick: () => void;
}) {
    return (
        <button
            type="button"
            aria-pressed={selected}
            onClick={onClick}
            className={`h-full rounded-2xl border p-4 text-left transition-colors sm:p-5 ${
                selected
                    ? "border-[var(--color-primary)] bg-[var(--color-primary)]/10 ring-1 ring-[var(--color-primary)]"
                    : "border-[var(--color-border)] hover:bg-[var(--color-surface-hover)]"
            }`}
        >
            <div className="flex items-center justify-between gap-3">
                <span className="font-semibold">{title}</span>

                <span
                    className={`h-5 w-5 shrink-0 rounded-full border-2 ${
                        selected
                            ? "border-[var(--color-primary)] bg-[var(--color-primary)]"
                            : "border-slate-300 dark:border-slate-600"
                    }`}
                />
            </div>

            <p className="mt-2 text-sm leading-relaxed text-[var(--color-text-secondary)]">
                {description}
            </p>
        </button>
    );
}

function Section({
                     title,
                     children,
                 }: {
    title: string;
    children: ReactNode;
}) {
    return (
        <section className="space-y-3">
            <h3 className="font-semibold">{title}</h3>
            {children}
        </section>
    );
}

export function QuizSessionSetup({
                                     exam,
                                     onStart,
                                     onCancel,
                                 }: Props) {
    const dialogRef = useRef<HTMLDialogElement>(null);

    const total = exam.questions.length;

    const allIds = exam.questions.map(
        (question) => question.question_id,
    );

    const [examTitle, setExamTitle] = useState(exam.title);
    const [savingTitle, setSavingTitle] = useState(false);
    const [titleError, setTitleError] = useState<string | null>(null);
    const savingRef = useRef(false);

    const [timed, setTimed] = useState(false);
    const [minutes, setMinutes] = useState("45");

    const [feedbackMode, setFeedbackMode] =
        useState<QuizSessionSettings["feedbackMode"]>("submit");

    const [saveProgress, setSaveProgress] = useState(true);
    const [customScope, setCustomScope] = useState(false);

    const [selectedIds, setSelectedIds] =
        useState<number[]>(allIds);

    const [draftIds, setDraftIds] =
        useState<number[]>(allIds);

    const [pickerOpen, setPickerOpen] = useState(false);

    const [rangeStart, setRangeStart] = useState("1");
    const [rangeEnd, setRangeEnd] = useState(
        String(Math.min(10, total)),
    );

    const [randomCount, setRandomCount] = useState(
        String(Math.min(10, total)),
    );

    useEffect(() => {
        const dialog = dialogRef.current;

        dialog?.showModal();

        return () => {
            dialog?.close();
        };
    }, []);

    const duration = Number(minutes);

    const validDuration =
        Number.isInteger(duration) &&
        duration >= 1 &&
        duration <= 600;

    const start = Number(rangeStart);
    const end = Number(rangeEnd);

    const validRange =
        Number.isInteger(start) &&
        Number.isInteger(end) &&
        start >= 1 &&
        end <= total &&
        start <= end;

    const randomSize = Number(randomCount);

    const validRandomCount =
        Number.isInteger(randomSize) &&
        randomSize >= 1 &&
        randomSize <= total;

    const questionCount = customScope
        ? selectedIds.length
        : total;

    const openPicker = () => {
        setDraftIds([...selectedIds]);
        setPickerOpen(true);
    };

    const closePicker = () => {
        setPickerOpen(false);
    };

    const toggleQuestion = (questionId: number) => {
        setDraftIds((previous) =>
            previous.includes(questionId)
                ? previous.filter((id) => id !== questionId)
                : [...previous, questionId],
        );
    };

    const applyRange = () => {
        if (!validRange) return;

        setDraftIds(allIds.slice(start - 1, end));
    };

    const applyRandom = () => {
        if (!validRandomCount) return;

        setDraftIds(
            randomQuestionIds(allIds, randomSize),
        );
    };

    const confirmSelection = () => {
        if (!draftIds.length) return;

        const chosen = new Set(draftIds);

        setSelectedIds(
            allIds.filter((id) => chosen.has(id)),
        );

        setCustomScope(true);
        setPickerOpen(false);
    };

    const handleStart = async () => {
        const title = examTitle.trim();

        if (
            savingRef.current ||
            !title ||
            title.length > 120 ||
            !questionCount ||
            (timed && !validDuration)
        ) {
            return;
        }

        savingRef.current = true;
        setSavingTitle(true);
        setTitleError(null);

        try {
            if (
                title !== exam.title &&
                !exam.id.startsWith("exam-")
            ) {
                await renameExam(exam.id, title);
            }

            onStart({
                durationMinutes: timed ? duration : null,
                feedbackMode,
                saveProgress,
                questionIds: customScope
                    ? selectedIds
                    : allIds,
            }, title);
        } catch (error) {
            setTitleError(
                userErrorMessage(error, "Không thể lưu tên bài kiểm tra."),
            );
        } finally {
            savingRef.current = false;
            setSavingTitle(false);
        }
    };

    const handleCancel = () => {
        if (savingRef.current) return;
        if (pickerOpen) {
            closePicker();
        } else {
            onCancel();
        }
    };

    return (
        <dialog
            ref={dialogRef}
            aria-labelledby="quiz-session-title"
            onCancel={(event) => {
                event.preventDefault();
                handleCancel();
            }}
            className="fixed inset-0 m-auto max-h-[92dvh] w-[calc(100%-1.5rem)] max-w-[720px] overflow-hidden rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-0 text-[var(--color-text)] shadow-2xl backdrop:bg-black/55"
        >
            <div className="flex max-h-[92dvh] flex-col">

                <header className="flex shrink-0 items-start justify-between gap-4 border-b border-[var(--color-border)] bg-[var(--color-bg-secondary)] p-5 sm:p-7">
                    <div>
                        <p className="text-xs font-bold tracking-widest text-[var(--color-primary)]">
                            CHUẨN BỊ LÀM BÀI
                        </p>

                        <h2
                            id="quiz-session-title"
                            className="mt-2 text-xl font-bold sm:text-2xl"
                        >
                            {pickerOpen
                                ? "Tùy chọn câu hỏi"
                                : "Thiết lập phiên làm bài"}
                        </h2>

                        <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                            {exam.title} · {total} câu hỏi
                        </p>
                    </div>

                    <button
                        type="button"
                        aria-label="Đóng"
                        onClick={handleCancel}
                        className="rounded-lg p-2 text-[var(--color-text-muted)] hover:bg-[var(--color-surface-hover)]"
                    >
                        <svg
                            className="h-5 w-5"
                            fill="none"
                            viewBox="0 0 24 24"
                            stroke="currentColor"
                            strokeWidth={2}
                        >
                            <path d="M6 6l12 12M6 18L18 6" />
                        </svg>
                    </button>
                </header>

                <main className="min-h-0 flex-1 space-y-6 overflow-y-auto p-5 sm:p-7">

                    {pickerOpen ? (
                        <>
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <p className="font-semibold text-[var(--color-primary)]">
                                    Đã chọn {draftIds.length}/{total} câu
                                </p>

                                <div className="flex gap-3 text-sm">
                                    <button
                                        type="button"
                                        onClick={() =>
                                            setDraftIds([...allIds])
                                        }
                                        className="font-medium text-[var(--color-primary)]"
                                    >
                                        Chọn tất cả
                                    </button>

                                    <button
                                        type="button"
                                        onClick={() => setDraftIds([])}
                                        className="text-[var(--color-text-secondary)]"
                                    >
                                        Bỏ chọn
                                    </button>
                                </div>
                            </div>

                            <div className="grid grid-cols-5 gap-2 sm:grid-cols-8">
                                {exam.questions.map((question, index) => {
                                    const selected = draftIds.includes(
                                        question.question_id,
                                    );

                                    return (
                                        <button
                                            type="button"
                                            key={question.question_id}
                                            aria-label={question.section_label
                                                ? `${question.section_label} - Câu ${question.pdf_question_number ?? question.question_id}`
                                                : `Câu ${index + 1}`}
                                            title={question.section_label
                                                ? `${question.section_label} - Câu ${question.pdf_question_number ?? question.question_id}`
                                                : `Câu ${index + 1}`}
                                            aria-pressed={selected}
                                            onClick={() =>
                                                toggleQuestion(
                                                    question.question_id,
                                                )
                                            }
                                            className={`aspect-square rounded-xl border text-sm font-semibold ${
                                                selected
                                                    ? "border-[var(--color-primary)] bg-[var(--color-primary)] text-white"
                                                    : "border-[var(--color-border)] bg-[var(--color-bg)]"
                                            }`}
                                        >
                                            {index + 1}
                                        </button>
                                    );
                                })}
                            </div>

                            <Section title="Chọn theo khoảng">
                                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                                    <label className="space-y-1 text-sm">
                                        <span>Từ câu</span>

                                        <input
                                            type="number"
                                            min={1}
                                            max={total}
                                            value={rangeStart}
                                            onChange={(e) =>
                                                setRangeStart(e.target.value)
                                            }
                                            className={numberInput}
                                        />
                                    </label>

                                    <label className="space-y-1 text-sm">
                                        <span>Đến câu</span>

                                        <input
                                            type="number"
                                            min={1}
                                            max={total}
                                            value={rangeEnd}
                                            onChange={(e) =>
                                                setRangeEnd(e.target.value)
                                            }
                                            className={numberInput}
                                        />
                                    </label>

                                    <button
                                        type="button"
                                        disabled={!validRange}
                                        onClick={applyRange}
                                        className={`${secondaryButton} col-span-2 self-end disabled:opacity-50 sm:col-span-1`}
                                    >
                                        Áp dụng
                                    </button>
                                </div>
                            </Section>

                            <Section title="Chọn ngẫu nhiên">
                                <div className="flex gap-3">
                                    <input
                                        type="number"
                                        aria-label="Số câu ngẫu nhiên"
                                        min={1}
                                        max={total}
                                        value={randomCount}
                                        onChange={(e) =>
                                            setRandomCount(e.target.value)
                                        }
                                        className={numberInput}
                                    />

                                    <button
                                        type="button"
                                        disabled={!validRandomCount}
                                        onClick={applyRandom}
                                        className={`${secondaryButton} shrink-0 disabled:opacity-50`}
                                    >
                                        Lấy ngẫu nhiên
                                    </button>
                                </div>
                            </Section>

                            <p className="text-xs text-[var(--color-text-muted)]">
                                Chọn theo khoảng hoặc ngẫu nhiên sẽ thay thế
                                danh sách đang chọn. Các câu được sắp xếp theo
                                thứ tự trong đề gốc.
                            </p>
                        </>
                    ) : (
                        <>
                            <Section title="Tên bài kiểm tra">
                                <input
                                    type="text"
                                    aria-label="Tên bài kiểm tra"
                                    maxLength={120}
                                    disabled={savingTitle}
                                    value={examTitle}
                                    onChange={(event) =>
                                        setExamTitle(event.target.value)
                                    }
                                    className={numberInput}
                                />

                                <p className="text-sm text-[var(--color-text-secondary)]">
                                    Tên bài kiểm tra được hiển thị trong lịch sử và thống kê.
                                </p>

                                {titleError && (
                                    <p role="alert" className="text-sm text-[var(--color-danger)]">
                                        {titleError}
                                    </p>
                                )}
                            </Section>

                            <section className={panel}>
                                <div className="flex items-center justify-between gap-4">
                                    <div>
                                        <h3 className="font-semibold">
                                            Giới hạn thời gian làm bài
                                        </h3>

                                        <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                                            {timed
                                                ? "Tự động nộp bài khi hết thời gian."
                                                : "Không giới hạn thời gian, làm bài thoải mái."}
                                        </p>
                                    </div>

                                    <Switch
                                        checked={timed}
                                        onChange={setTimed}
                                        label="Giới hạn thời gian làm bài"
                                    />
                                </div>

                                {timed && (
                                    <div className="mt-5 space-y-3">
                                        <label className="flex items-center gap-3 text-sm">
                                            <input
                                                type="number"
                                                min={1}
                                                max={600}
                                                value={minutes}
                                                aria-label="Thời gian làm bài"
                                                onChange={(e) =>
                                                    setMinutes(e.target.value)
                                                }
                                                className={`${numberInput} max-w-32`}
                                            />
                                            phút
                                        </label>

                                        <div className="flex flex-wrap gap-2">
                                            {[15, 30, 45, 60, 90].map((value) => (
                                                <button
                                                    type="button"
                                                    key={value}
                                                    onClick={() =>
                                                        setMinutes(String(value))
                                                    }
                                                    className={`rounded-lg border px-3 py-1.5 text-sm ${
                                                        duration === value
                                                            ? "border-[var(--color-primary)] text-[var(--color-primary)]"
                                                            : "border-[var(--color-border)]"
                                                    }`}
                                                >
                                                    {value} phút
                                                </button>
                                            ))}
                                        </div>

                                        {!validDuration && (
                                            <p className="text-sm text-[var(--color-danger)]">
                                                Nhập số nguyên từ 1 đến 600 phút.
                                            </p>
                                        )}
                                    </div>
                                )}
                            </section>

                            <Section title="Chế độ hiển thị đáp án">
                                <div className="grid gap-3 sm:grid-cols-2">
                                    <ChoiceCard
                                        selected={feedbackMode === "submit"}
                                        title="Sau khi nộp bài"
                                        description="Chế độ thi thử — chấm điểm và hiển thị giải thích sau khi hoàn thành toàn bộ bài."
                                        onClick={() => setFeedbackMode("submit")}
                                    />

                                    <ChoiceCard
                                        selected={feedbackMode === "instant"}
                                        title="Ngay sau khi chọn"
                                        description="Chế độ luyện tập — biết đúng/sai và xem giải thích sau mỗi câu."
                                        onClick={() => setFeedbackMode("instant")}
                                    />
                                </div>
                            </Section>

                            <section className={panel}>
                                <div className="flex items-center justify-between gap-4">
                                    <div>
                                        <h3 className="font-semibold">
                                            Lưu vào tiến trình học tập
                                        </h3>

                                        <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                                            Điểm số và thời gian làm bài sẽ được
                                            lưu vào trang Thống kê.
                                        </p>
                                    </div>

                                    <Switch
                                        checked={saveProgress}
                                        onChange={setSaveProgress}
                                        label="Lưu vào tiến trình học tập"
                                    />
                                </div>
                            </section>

                            <Section title="Phạm vi câu hỏi">
                                <div className="grid gap-3 sm:grid-cols-2">
                                    <ChoiceCard
                                        selected={!customScope}
                                        title="Toàn bộ đề"
                                        description={`Làm đầy đủ tất cả ${total} câu hỏi trong đề.`}
                                        onClick={() => setCustomScope(false)}
                                    />

                                    <ChoiceCard
                                        selected={customScope}
                                        title="Tùy chọn câu hỏi"
                                        description={
                                            customScope
                                                ? `Đã chọn ${selectedIds.length}/${total} câu. Nhấn để thay đổi.`
                                                : "Chọn câu cụ thể, chọn theo khoảng hoặc lấy ngẫu nhiên."
                                        }
                                        onClick={openPicker}
                                    />
                                </div>
                            </Section>
                        </>
                    )}
                </main>

                <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-[var(--color-border)] bg-[var(--color-bg-secondary)] p-5 sm:p-7">
                    <button
                        type="button"
                        onClick={handleCancel}
                        className={secondaryButton}
                    >
                        Quay lại
                    </button>

                    {pickerOpen ? (
                        <button
                            type="button"
                            disabled={!draftIds.length}
                            onClick={confirmSelection}
                            className={primaryButton}
                        >
                            Xác nhận ({draftIds.length} câu)
                        </button>
                    ) : (
                        <button
                            type="button"
                            disabled={
                                savingTitle ||
                                !examTitle.trim() ||
                                !questionCount ||
                                (timed && !validDuration)
                            }
                            onClick={handleStart}
                            className={primaryButton}
                        >
                            {savingTitle
                                ? "Đang lưu..."
                                : `Bắt đầu làm bài (${questionCount} câu)`}
                        </button>
                    )}
                </footer>
            </div>
        </dialog>
    );
}

export function QuizSessionTimer({
                                     deadline,
                                     submitted,
                                     onExpire,
                                 }: {
    deadline: number;
    submitted: boolean;
    onExpire: () => void;
}) {
    const [remaining, setRemaining] = useState(() =>
        Math.max(
            0,
            Math.ceil((deadline - Date.now()) / 1000),
        ),
    );

    useEffect(() => {
        if (submitted) return;

        const tick = () => {
            const seconds = Math.max(
                0,
                Math.ceil((deadline - Date.now()) / 1000),
            );

            setRemaining(seconds);

            if (seconds === 0) {
                onExpire();
            }
        };

        const interval = window.setInterval(tick, 250);

        document.addEventListener(
            "visibilitychange",
            tick,
        );

        return () => {
            window.clearInterval(interval);

            document.removeEventListener(
                "visibilitychange",
                tick,
            );
        };
    }, [deadline, submitted, onExpire]);

    const minutes = Math.floor(remaining / 60);
    const seconds = remaining % 60;

    if (submitted) return null;

    return (
        <span
            aria-label="Thời gian còn lại"
            className={`rounded-full border px-3 py-1.5 font-mono text-sm font-semibold ${
                remaining <= 60
                    ? "border-[var(--color-danger)] text-[var(--color-danger)]"
                    : "border-[var(--color-border)] text-[var(--color-text)]"
            }`}
        >
            {String(minutes).padStart(2, "0")}:
            {String(seconds).padStart(2, "0")}
        </span>
    );
}