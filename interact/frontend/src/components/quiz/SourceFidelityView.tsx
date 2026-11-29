import { useState } from "react";
import { cropQuestionImage } from "../../services/api";
import type { Question } from "../../types/types";

const FORMAT_DEPENDENT =
    /\bunderlined\s+(?:part|word|phrase|letters?|characters?|sound)s?\b|\bgạch\s+chân\b/iu;

function missingMedia(question: Question): boolean {
    const content = [
        question.question,
        ...(question.options ?? []).map(option => option.content),
        ...(question.statements ?? []).map(statement => statement.content),
    ].join("\n");

    const paths = [
        ...content.matchAll(
            /<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["'][^>]*>|!\[[^\]]*\]\(([^)]+)\)/gi,
        ),
    ];

    return paths.some(match =>
        !Object.prototype.hasOwnProperty.call(
            question.inline_images ?? {},
            match[1] ?? match[2],
        ),
    );
}

function needsSourceReview(question: Question): boolean {
    return Boolean(
        missingMedia(question) ||
        question.requires_source_image ||
        question.question_image_url ||
        question.response_mode === "review" ||
        question.formula_review?.length ||
        FORMAT_DEPENDENT.test(question.question),
    );
}

export function SourceFidelityView({
                                       question,
                                   }: {
    question: Question;
}) {
    const requiresReview = needsSourceReview(question);

    const sourceAvailable = Boolean(
        question.question_record_id &&
        question.has_source_pdf === true,
    );

    if (!requiresReview && !sourceAvailable) {
        return null;
    }

    return (
        <SourceImagePanel
            key={JSON.stringify([
                question.question_record_id,
                question.question_id,
                question.question_image_url ?? null,
            ])}
            question={question}
            requiresReview={requiresReview}
        />
    );
}

function SourceImagePanel({
                              question,
                              requiresReview,
                          }: {
    question: Question;
    requiresReview: boolean;
}) {
    const [open, setOpen] = useState(
        Boolean(
            question.question_image_url &&
            (missingMedia(question) || question.formula_review?.length),
        ),
    );

    const [imageUrl, setImageUrl] = useState(
        question.question_image_url || "",
    );

    const [source, setSource] = useState("");
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState("");

    const recordId = question.question_record_id;

    const canRequest = Boolean(
        recordId && question.has_source_pdf !== false,
    );

    async function requestImage(force = false) {
        if (!recordId || !canRequest || loading) {
            return;
        }

        setLoading(true);
        setError("");

        try {
            const result = await cropQuestionImage(
                recordId,
                force,
                true,
            );

            if (
                result.crop_status !== "success" ||
                !result.image_url
            ) {
                throw new Error(
                    "Không thể lấy ảnh câu hỏi gốc.",
                );
            }

            setImageUrl(result.image_url);
            setSource(result.source || "");
        } catch {
            setError(
                "Không thể tải ảnh gốc. Hãy thử lại.",
            );
        } finally {
            setLoading(false);
        }
    }

    function toggle() {
        if (open) {
            setOpen(false);
            return;
        }

        setOpen(true);

        if (!imageUrl && canRequest) {
            void requestImage();
        }
    }

    return (
        <section
            className="mb-5 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg-secondary)] p-4"
            aria-label="Đối chiếu định dạng PDF gốc"
        >
            {requiresReview && (
                <>
                    <p className="text-sm font-medium text-[var(--color-text)]">
                        {question.formula_review?.length
                            ? "Công thức cần đối chiếu PDF gốc"
                            : "Đối chiếu câu hỏi với PDF gốc"}
                    </p>

                    <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
                        Hãy xem ảnh gốc nếu nội dung hiển thị
                        chưa đầy đủ hoặc không đúng định dạng.
                        Ảnh có thể chứa đáp án hoặc dấu chấm tay.
                    </p>
                </>
            )}

            <div
                className={
                    requiresReview
                        ? "mt-3 flex flex-wrap gap-2"
                        : "flex flex-wrap gap-2"
                }
            >
                {(imageUrl || canRequest) && (
                    <button
                        type="button"
                        onClick={toggle}
                        aria-expanded={open}
                        className="rounded-md border border-[var(--color-border)] px-3 py-2 text-sm font-medium text-[var(--color-primary)]"
                    >
                        {open
                            ? "Ẩn ảnh gốc"
                            : "Xem ảnh câu hỏi trên PDF"}
                    </button>
                )}

                {open && canRequest && (
                    <button
                        type="button"
                        disabled={loading}
                        onClick={() => void requestImage(true)}
                        className="rounded-md border border-[var(--color-border)] px-3 py-2 text-sm font-medium text-[var(--color-primary)] disabled:opacity-50"
                    >
                        {loading
                            ? "Đang xử lý..."
                            : "Tạo lại ảnh gốc"}
                    </button>
                )}
            </div>

            {!imageUrl && !canRequest && (
                <p className="mt-2 text-sm text-[var(--color-text-secondary)]">
                    Không có ảnh PDF gốc để đối chiếu.
                </p>
            )}

            {open && (
                <div
                    className="mt-3"
                    aria-busy={loading}
                >
                    {!requiresReview && (
                        <p className="mb-2 text-xs text-[var(--color-text-secondary)]">
                            Ảnh PDF gốc có thể chứa đáp án
                            hoặc dấu chấm tay.
                        </p>
                    )}

                    {loading && (
                        <p
                            role="status"
                            className="text-sm"
                        >
                            Đang tải ảnh gốc...
                        </p>
                    )}

                    {error && (
                        <p
                            role="alert"
                            className="text-sm text-[var(--color-danger)]"
                        >
                            {error}
                        </p>
                    )}

                    {source === "paddleocr_review_group" && (
                        <p className="mb-2 text-xs text-[var(--color-text-secondary)]">
                            Ảnh chứa một nhóm câu hỏi do các
                            vùng văn bản gốc chồng lấn nhau.
                            Hãy đối chiếu đúng số câu.
                        </p>
                    )}

                    {source === "full_page_fallback" && (
                        <p className="mb-2 text-xs text-[var(--color-text-secondary)]">
                            Không thể xác định chính xác ranh
                            giới câu hỏi. Đang hiển thị trang
                            PDF gốc.
                        </p>
                    )}

                    {imageUrl && !error && !loading && (
                        <img
                            src={imageUrl}
                            alt={`Vùng PDF gốc chứa câu ${question.question_id}`}
                            className="block h-auto w-full rounded-lg border border-[var(--color-border)] bg-white object-contain"
                            onError={() =>
                                setError(
                                    "Ảnh không tải được hoặc liên kết đã hết hạn.",
                                )
                            }
                        />
                    )}

                    {error && canRequest && (
                        <button
                            type="button"
                            disabled={loading}
                            onClick={() => void requestImage()}
                            className="mt-2 text-sm font-medium text-[var(--color-primary)] disabled:opacity-50"
                        >
                            Tải lại ảnh
                        </button>
                    )}
                </div>
            )}
        </section>
    );
}
