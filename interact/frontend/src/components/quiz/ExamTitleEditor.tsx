import { userErrorMessage } from "../../utils/userMessages";
import { useState } from "react";
import { renameExam } from "../../services/api";

interface Props {
    examId: string;
    name: string;
    onRenamed: (name: string) => void;
}

export function ExamTitleEditor({
                                    examId,
                                    name,
                                    onRenamed,
                                }: Props) {
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(name);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const title = draft.trim();

    const openEditor = () => {
        setDraft(name);
        setError(null);
        setEditing(true);
    };

    const cancelEditor = () => {
        if (saving) return;

        setEditing(false);
        setError(null);
    };

    const save = async () => {
        if (
            saving ||
            !title ||
            title.length > 120
        ) {
            return;
        }

        if (title === name) {
            setEditing(false);
            return;
        }

        setSaving(true);
        setError(null);

        try {
            const result = await renameExam(
                examId,
                title,
            );

            onRenamed(result.name);
            setEditing(false);
        } catch (cause: unknown) {
            setError(
                userErrorMessage(cause, "Không thể đổi tên bài kiểm tra."),
            );
        } finally {
            setSaving(false);
        }
    };

    if (!editing) {
        return (
            <button
                type="button"
                onClick={openEditor}
                className="mt-2 inline-flex items-center gap-1.5 text-sm font-medium text-[var(--color-primary)] hover:underline"
            >
                <svg
                    className="h-4 w-4"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={1.8}
                >
                    <path d="M12 20h9" />
                    <path d="m16.5 3.5 4 4L9 19l-5 1 1-5Z" />
                </svg>

                Đổi tên
            </button>
        );
    }

    return (
        <form
            onSubmit={(event) => {
                event.preventDefault();
                void save();
            }}
            className="mt-3 space-y-2"
        >
            <input
                type="text"
                autoFocus
                aria-label="Tên bài kiểm tra"
                maxLength={120}
                disabled={saving}
                value={draft}
                onChange={(event) =>
                    setDraft(event.target.value)
                }
                onKeyDown={(event) => {
                    if (event.key === "Escape") {
                        cancelEditor();
                    }
                }}
                className="w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-sm outline-none focus:border-[var(--color-primary)]"
            />

            <div className="flex flex-wrap items-center gap-2">
                <button
                    type="submit"
                    disabled={
                        saving ||
                        !title ||
                        title.length > 120
                    }
                    className="rounded-lg bg-[var(--color-primary)] px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                >
                    {saving ? "Đang lưu..." : "Lưu tên"}
                </button>

                <button
                    type="button"
                    disabled={saving}
                    onClick={cancelEditor}
                    className="rounded-lg border border-[var(--color-border)] px-3 py-1.5 text-sm"
                >
                    Hủy
                </button>

                <span className="text-xs text-[var(--color-text-muted)]">
                    {draft.length}/120
                </span>
            </div>

            {error && (
                <p
                    role="alert"
                    className="text-sm text-[var(--color-danger)]"
                >
                    {error}
                </p>
            )}
        </form>
    );
}