import { requireSupabase } from "./supabase";

/**
 * API service layer for communicating with the FastAPI backend.
 * Supports authenticated requests and asynchronous PDF jobs.
 */

import type {
    ApiResponse,
    Exam,
    ProcessedExamSummary,
    RedMarkDetection,
    Subject,
    UploadResponse,
    UploadJob,
} from "../types/types";
import { summarizeAttemptedExams, type AttemptSummaryRow } from "./attemptHistory";

const configuredApiOrigin =
    import.meta.env.VITE_API_BASE_URL?.trim();

const API_ORIGIN = (
    configuredApiOrigin ||
    (import.meta.env.DEV ? "http://localhost:8000" : "")
)
    .replace(/\/+$/, "")
    .replace(/\/api$/i, "");

const API_BASE_URL = `${API_ORIGIN}/api`;

const REQUEST_TIMEOUT_MS = 20_000;
const EXAM_LOAD_TIMEOUT_MS = 120_000;
const UPLOAD_TIMEOUT_MS = 180_000;
const SYLLABUS_TIMEOUT_MS = 600_000;
const POLLING_INTERVAL_MS = 2_000;
const MAX_POLLING_TIME_MS = 600_000;

export class ApiHttpError extends Error {
    readonly status: number;

    constructor(status: number, message: string) {
        super(message);
        this.status = status;
    }
}

export interface SyllabusDocument {
    document_id: string;
    title: string;
    subject: string | null;
    source_file: string;
    processing_status: string;
    created_at: string;
    updated_at: string;
    metadata: Record<string, unknown>;
}

export interface SyllabusUploadResult {
    document_id: string;
    title: string;
    subject: string | null;
    status: string;
    chunk_count: number;
}

export interface GeneratedSyllabusQuestion {
    question: string;
    options: Array<{ label: string; content: string }>;
    correct_answer_index: number;
    correct_answer: string;
    explanation: string;
    difficulty: "easy" | "medium" | "hard";
    grounding_type: "source_supported" | "syllabus_aligned";
    source_references: Array<{
        chunk_id: string;
        source_pages: number[];
    }>;
}

export interface SyllabusQuestionGenerationResult {
    document_id: string;
    document_title: string;
    topic: string;
    status: "generated" | "insufficient_context";
    message: string | null;
    questions: GeneratedSyllabusQuestion[];
}

export function resolveApiUrl(
    path: string | null | undefined,
): string | null {
    if (!path) return null;

    return path.startsWith("http")
        ? path
        : `${API_ORIGIN}${path}`;
}

type AuthorizationProvider = () => Promise<string>;

let authorization: AuthorizationProvider | null | undefined;

export function configureLocalApi(): void {
    authorization = null;
}

export function configureAuthenticatedApi(
    provider: AuthorizationProvider,
): void {
    authorization = provider;
}

export function usesUploadJobs(): boolean {
    return authorization !== null;
}

async function getAuthorizationHeader(): Promise<string | null> {
    if (authorization === undefined) {
        throw new Error("API mode has not been configured.");
    }

    if (authorization === null) return null;

    const header = await authorization();

    if (!header.trim()) {
        throw new Error("Missing authorization header.");
    }

    return header;
}

function errorMessage(
    payload: unknown,
    fallback: string,
): string {
    if (!payload || typeof payload !== "object") {
        return fallback;
    }

    const error = payload as {
        detail?: unknown;
        message?: unknown;
    };

    if (typeof error.detail === "string" && error.detail) {
        return error.detail;
    }

    if (Array.isArray(error.detail)) {
        const messages = error.detail.map((item: unknown) => {
            if (
                item &&
                typeof item === "object" &&
                "msg" in item
            ) {
                return String(item.msg);
            }

            return typeof item === "string" ? item : "";
        }).filter(Boolean);

        if (messages.length) {
            return messages.join("; ");
        }
    }

    return typeof error.message === "string" && error.message
        ? error.message
        : fallback;
}

async function fetchApi<T>(
    endpoint: string,
    options?: RequestInit,
    timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<T> {
    const headers = new Headers(options?.headers);

    const authorizationHeader = await getAuthorizationHeader();

    if (authorizationHeader !== null) {
        headers.set("Authorization", authorizationHeader);
    }

    if (
        options?.body != null &&
        !(options.body instanceof FormData) &&
        !headers.has("Content-Type")
    ) {
        headers.set("Content-Type", "application/json");
    }

    const timeoutSignal = AbortSignal.timeout(timeoutMs);

    const signal = options?.signal
        ? AbortSignal.any([
            options.signal,
            timeoutSignal,
        ])
        : timeoutSignal;

    try {
        const response = await fetch(
            `${API_BASE_URL}${endpoint}`,
            {
                ...options,
                headers,
                signal,
            },
        );

        const payload = await response.json().catch((error) => {
            if (signal.aborted) {
                throw error;
            }

            return null;
        });

        if (!response.ok) {
            throw new ApiHttpError(response.status, errorMessage(
                payload,
                `HTTP ${response.status}`,
            ));
        }

        if (
            !payload ||
            typeof payload !== "object"
        ) {
            throw new Error(
                "Máy chủ trả về dữ liệu không hợp lệ.",
            );
        }

        const result = payload as ApiResponse<T>;

        if (!result.success) {
            throw new Error(
                result.message ||
                "Đã xảy ra lỗi khi gọi API.",
            );
        }

        return result.data;
    } catch (error) {
        if (options?.signal?.aborted) {
            throw error;
        }

        if (timeoutSignal.aborted) {
            throw new Error(
                "Máy chủ phản hồi quá lâu. " +
                "Hãy kiểm tra kết nối và backend.",
                { cause: error },
            );
        }

        if (error instanceof TypeError) {
            throw new Error(
                "Không thể kết nối máy chủ. " +
                "Hãy kiểm tra backend và địa chỉ API.",
                { cause: error },
            );
        }

        throw error;
    }
}

// Subject endpoints.

export async function getSubjects(): Promise<Subject[]> {
    return fetchApi<Subject[]>("/subjects");
}

export async function getExamsBySubject(
    subjectId: string,
): Promise<Exam[]> {
    return fetchApi<Exam[]>(
        `/subjects/${subjectId}/exams`,
    );
}

// Exam endpoints.

export async function getExam(
    examId: string,
): Promise<Exam> {
    // A cloud exam may contain many private images.
    // The backend currently signs their URLs before replying.
    // Use a separate timeout instead of increasing it globally.
    const exam = await fetchApi<Exam>(
        `/exams/${encodeURIComponent(examId)}`,
        undefined,
        EXAM_LOAD_TIMEOUT_MS,
    );

    return {
        ...exam,
        questions: exam.questions.map((question) => ({
            ...question,
            question_image_url: resolveApiUrl(
                question.question_image_url,
            ),
        })),
    };
}

export async function renameExam(
    examId: string,
    name: string,
): Promise<{ id: string; name: string }> {
    const title = name.trim();

    if (!title || title.length > 120) {
        throw new Error(
            "Tên bài kiểm tra phải có từ 1 đến 120 ký tự.",
        );
    }

    return fetchApi<{ id: string; name: string }>(
        `/exams/${encodeURIComponent(examId)}`,
        {
            method: "PATCH",
            body: JSON.stringify({ name: title }),
        },
    );
}

export async function getProcessedExams(): Promise<
    ProcessedExamSummary[]
> {
    return fetchApi<ProcessedExamSummary[]>("/exams");
}

// Authenticated syllabus RAG endpoints.

export async function getAttemptedExams(signal?: AbortSignal) {
    const attempts = await fetchApi<AttemptSummaryRow[]>("/attempts", { signal, cache: "no-store" });
    return summarizeAttemptedExams(attempts);
}

export async function getSyllabi(): Promise<SyllabusDocument[]> {
    return fetchApi<SyllabusDocument[]>("/syllabi");
}

export async function uploadSyllabus(
    file: File,
    title: string,
    subject?: string,
): Promise<SyllabusUploadResult> {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("title", title);
    if (subject?.trim()) {
        formData.append("subject", subject.trim());
    }

    return fetchApi<SyllabusUploadResult>(
        "/syllabi",
        { method: "POST", body: formData },
        SYLLABUS_TIMEOUT_MS,
    );
}

export async function generateSyllabusQuestions(
    documentId: string,
    request: {
        topic: string;
        question_count: number;
        difficulty: "easy" | "medium" | "hard";
        language: string;
        top_k?: number;
        exam_id?: string;
    },
): Promise<SyllabusQuestionGenerationResult> {
    return fetchApi<SyllabusQuestionGenerationResult>(
        `/syllabi/${encodeURIComponent(documentId)}/generate`,
        {
            method: "POST",
            body: JSON.stringify(request),
        },
        SYLLABUS_TIMEOUT_MS,
    );
}

// Question image and red-mark detection endpoints.

export async function cropQuestionImage(
    questionRecordId: string,
    force = false,
    preview = false,
) {
    const result = await fetchApi<{
        image_url: string;
        crop_status: string;
        page_number: number;
        source: string;
        cached: boolean;
    }>(
        `/questions/${questionRecordId}/crop-image?force=${force}&preview=${preview}`,
        {
            method: "POST",
        },
        EXAM_LOAD_TIMEOUT_MS,
    );

    return {
        ...result,
        image_url:
            preview &&
            typeof result.image_url === "string" &&
            result.image_url.startsWith("data:image/png;base64,")
                ? result.image_url
                : resolveApiUrl(result.image_url) || "",
    };
}

export async function detectRedMark(
    questionRecordId: string,
    force = false,
): Promise<RedMarkDetection> {
    return fetchApi<RedMarkDetection>(
        `/questions/${questionRecordId}/detect-red-mark?force=${force}`,
        {
            method: "POST",
        },
    );
}

export async function confirmRedAnswer(
    questionRecordId: string,
    answer: string | null,
) {
    return fetchApi<RedMarkDetection>(
        `/questions/${questionRecordId}/red-mark-confirmation`,
        {
            method: "PATCH",
            body: JSON.stringify({ answer }),
        },
    );
}

// Quiz attempt endpoints.

export async function saveQuizAttempt(
    examId: string,
    attempt: {
        score: number;
        total_questions: number;
        correct_answers_count: number;
        time_spent: number;
        answers: Record<string, unknown>;
        question_results: unknown[];
        completed_at: number;
    },
) {
    return fetchApi<{
        id: string;
        completed_at: number;
    }>(
        `/exams/${examId}/attempts`,
        {
            method: "POST",
            body: JSON.stringify(attempt),
        },
    );
}

// Shared multipart upload payload.

function createUploadForm(
    file: File,
    model: string,
): FormData {
    const formData = new FormData();

    formData.append("file", file);
    formData.append("model", model);

    return formData;
}

// Legacy synchronous upload endpoint.

export async function uploadPdf(
    file: File,
    model = "PaddleOCR-VL-1.6",
    signal?: AbortSignal,
): Promise<UploadResponse> {
    return fetchApi<UploadResponse>(
        "/upload",
        {
            method: "POST",
            body: createUploadForm(file, model),
            signal,
        },
        MAX_POLLING_TIME_MS,
    );
}

// Asynchronous Request-Reply: submit a new upload job.

async function pdfDigest(blob: Blob): Promise<string> {
    const digest = await crypto.subtle.digest(
        "SHA-256",
        await blob.arrayBuffer(),
    );

    return Array.from(
        new Uint8Array(digest),
        byte => byte.toString(16).padStart(2, "0"),
    ).join("");
}

async function createDirectUploadJob(
    file: File,
    model: string,
    signal?: AbortSignal,
): Promise<UploadJob> {

    if (file.size < 1 || file.size > 30 * 1024 * 1024) {
        throw new Error("Dung lượng PDF không hợp lệ.");
    }

    const supabase = requireSupabase();

    const {
        data: { session },
        error: sessionError,
    } = await supabase.auth.getSession();

    if (sessionError || !session) {
        throw new Error("Phiên đăng nhập không hợp lệ.");
    }

    const spec = {
        filename: file.name,
        model,
        sha256: await pdfDigest(file),
        size: file.size,
    };

    signal?.throwIfAborted();

    const plan = await fetchApi<{
        exam_id: string;
        source_path: string;
    }>("/upload/direct-plan", {
        method: "POST",
        body: JSON.stringify(spec),
        signal,
    });

    if (
        plan.source_path !==
        `${session.user.id}/pdfs/${plan.exam_id}.pdf`
    ) {
        throw new Error("Đường dẫn PDF không hợp lệ.");
    }

    signal?.throwIfAborted();

    const bucket = supabase.storage.from("quizpdf-private");
    const started = performance.now();

    const { error } = await bucket.upload(
        plan.source_path,
        file,
        {
            contentType: "application/pdf",
            upsert: false,
        },
    );

    signal?.throwIfAborted();

    if (error) {
        // Retry or uncertain response: reuse only exact bytes.
        // Never overwrite or delete an existing source object.
        const {
            data,
            error: downloadError,
        } = await bucket.download(plan.source_path);

        if (
            downloadError
            || !data
            || data.size !== file.size
            || await pdfDigest(data) !== spec.sha256
        ) {
            throw new Error(
                `Không thể upload PDF: ${error.message}`,
            );
        }
    }

    console.info(
        "quizpdf:direct_source seconds=",
        (performance.now() - started) / 1000,
    );

    signal?.throwIfAborted();

    return fetchApi<UploadJob>(
        "/upload/direct-jobs",
        {
            method: "POST",
            body: JSON.stringify({
                ...spec,
                exam_id: plan.exam_id,
            }),
            signal,
        },
        UPLOAD_TIMEOUT_MS,
    );
}

export async function createUploadJob(
    file: File,
    model = "PaddleOCR-VL-1.6",
    signal?: AbortSignal,
): Promise<UploadJob> {
    const preferDirectUpload =
        import.meta.env.VITE_DIRECT_PDF_UPLOAD === "1"
        || (
            !import.meta.env.DEV
            && import.meta.env.VITE_DIRECT_PDF_UPLOAD !== "0"
        )
        || file.size > 4 * 1024 * 1024;

    if (preferDirectUpload && usesUploadJobs()) {
        return createDirectUploadJob(file, model, signal);
    }

    return fetchApi<UploadJob>(
        "/upload/jobs",
        {
            method: "POST",
            body: createUploadForm(file, model),
            signal,
        },
        UPLOAD_TIMEOUT_MS,
    );
}

// Asynchronous Request-Reply: query an existing job.

export async function getUploadJob(
    jobId: string,
    signal?: AbortSignal,
): Promise<UploadJob> {
    return fetchApi<UploadJob>(
        `/upload/jobs/${encodeURIComponent(jobId)}`,
        {
            method: "GET",
            cache: "no-store",
            signal,
        },
    );
}

export function isActiveUploadJob(
    job: UploadJob | null,
): boolean {
    return (
        job?.status === "queued" ||
        job?.status === "processing"
    );
}

// Abortable delay prevents overlapping polling requests.

function wait(
    milliseconds: number,
    signal: AbortSignal,
): Promise<void> {
    return new Promise((resolve, reject) => {
        if (signal.aborted) {
            reject(signal.reason);
            return;
        }

        const onAbort = () => {
            window.clearTimeout(timer);
            reject(signal.reason);
        };

        const timer = window.setTimeout(() => {
            signal.removeEventListener(
                "abort",
                onAbort,
            );
            resolve();
        }, milliseconds);

        signal.addEventListener(
            "abort",
            onAbort,
            {
                once: true,
            },
        );
    });
}

/**
 * Poll an existing upload job until completion or failure.
 * This function never submits another PDF.
 */
export async function waitForUploadJob(
    initialJob: UploadJob,
    onUpdate: (job: UploadJob) => void,
    signal: AbortSignal,
): Promise<UploadResponse> {
    const pollingTimeout = AbortSignal.timeout(
        MAX_POLLING_TIME_MS,
    );

    const pollingSignal = AbortSignal.any([
        signal,
        pollingTimeout,
    ]);

    let job = initialJob;

    try {
        while (true) {
            pollingSignal.throwIfAborted();

            onUpdate(job);

            if (job.status === "completed") {
                if (!job.result?.exam_id) {
                    throw new Error(
                        "Tác vụ đã hoàn thành nhưng " +
                        "không có thông tin đề thi.",
                    );
                }

                return job.result;
            }

            if (job.status === "failed") {
                throw new Error(
                    job.error ||
                    "Không thể xử lý tài liệu PDF.",
                );
            }

            if (!isActiveUploadJob(job)) {
                throw new Error(
                    "Máy chủ trả về trạng thái " +
                    "tác vụ không hợp lệ.",
                );
            }

            await wait(
                POLLING_INTERVAL_MS,
                pollingSignal,
            );

            job = await getUploadJob(
                job.job_id,
                pollingSignal,
            );
        }
    } catch (error) {
        if (signal.aborted) {
            throw error;
        }

        if (pollingTimeout.aborted) {
            throw new Error(
                "Đã hết thời gian theo dõi tác vụ. " +
                "PDF có thể vẫn đang được xử lý. " +
                "Hãy tiếp tục theo dõi thay vì tải lại tệp.",
                { cause: error },
            );
        }

        throw error;
    }
}
