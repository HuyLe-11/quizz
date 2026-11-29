type ErrorDetails = {
    message?: unknown;
    status?: unknown;
    code?: unknown;
    name?: unknown;
};

const SESSION_MESSAGE =
    "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";

const NETWORK_MESSAGE =
    "Không thể kết nối với hệ thống. Vui lòng kiểm tra kết nối Internet và thử lại.";

const TIMEOUT_MESSAGE =
    "Hệ thống phản hồi chậm hơn dự kiến. Vui lòng thử lại sau.";

const UNAVAILABLE_MESSAGE =
    "Dịch vụ hiện chưa khả dụng. Vui lòng thử lại sau.";

const EXACT_MESSAGES = new Map<string, string>([
    [
        "invalid login credentials",
        "Email hoặc mật khẩu không chính xác. Vui lòng kiểm tra lại.",
    ],
    [
        "email not confirmed",
        "Email chưa được xác nhận. Vui lòng kiểm tra hộp thư của bạn.",
    ],
    [
        "user already registered",
        "Email này đã được đăng ký. Bạn có thể đăng nhập bằng tài khoản hiện có.",
    ],
    [
        "unable to validate email address: invalid format",
        "Địa chỉ email không hợp lệ.",
    ],
    [
        "password should be at least 6 characters.",
        "Mật khẩu cần có ít nhất 6 ký tự.",
    ],
    [
        "authentication required.",
        SESSION_MESSAGE,
    ],
    [
        "missing authorization header.",
        SESSION_MESSAGE,
    ],
    [
        "phiên đăng nhập không hợp lệ.",
        SESSION_MESSAGE,
    ],
    [
        "phiên đăng nhập không hợp lệ. vui lòng đăng nhập lại.",
        SESSION_MESSAGE,
    ],
    [
        "phiên đăng nhập đã thay đổi. vui lòng đăng nhập lại.",
        "Tài khoản đã thay đổi. Vui lòng đăng nhập lại.",
    ],
    [
        "failed to fetch",
        NETWORK_MESSAGE,
    ],
    [
        "networkerror when attempting to fetch resource.",
        NETWORK_MESSAGE,
    ],
    [
        "máy chủ phản hồi quá lâu. hãy kiểm tra kết nối và backend.",
        TIMEOUT_MESSAGE,
    ],
    [
        "không thể kết nối máy chủ. hãy kiểm tra backend và địa chỉ api.",
        NETWORK_MESSAGE,
    ],
    [
        "the uploaded pdf is empty.",
        "Tệp PDF không có nội dung. Vui lòng chọn tài liệu khác.",
    ],
    [
        "syllabus not found.",
        "Không tìm thấy đề cương đã chọn.",
    ],
    [
        "exam not found.",
        "Không tìm thấy đề thi đã chọn.",
    ],
    [
        "không tìm thấy đề thi.",
        "Không tìm thấy đề thi đã chọn.",
    ],
    [
        "hàng đợi pdf đã đầy.",
        "Hệ thống đang xử lý nhiều tài liệu. Vui lòng thử lại sau.",
    ],
    [
        "gemini quota is temporarily exhausted. retry later.",
        "Tính năng AI đang tạm thời quá tải. Vui lòng thử lại sau.",
    ],
    [
        "question generation service is unavailable. retry later.",
        "Tính năng tạo câu hỏi hiện chưa khả dụng. Vui lòng thử lại sau.",
    ],
    [
        "question generation returned an invalid response. retry later.",
        "Chưa thể tạo được bộ câu hỏi phù hợp. Vui lòng thử lại.",
    ],
    [
        "tên bài kiểm tra phải có từ 1 đến 120 ký tự.",
        "Tên bài kiểm tra phải có từ 1 đến 120 ký tự.",
    ],
    [
        "tên bài kiểm tra không được để trống.",
        "Vui lòng nhập tên bài kiểm tra.",
    ],
    [
        "đặt con trỏ tại vị trí cần tách trong nội dung.",
        "Hãy đặt con trỏ tại vị trí muốn tách câu hỏi.",
    ],
    [
        "hai câu sau khi tách phải có nội dung.",
        "Hai câu sau khi tách đều cần có nội dung.",
    ],
    [
        "chỉ gộp các câu trong cùng một phần.",
        "Bạn chỉ có thể gộp các câu thuộc cùng một phần.",
    ],
    [
        "câu hỏi không có danh sách mệnh đề.",
        "Câu hỏi này không có các mệnh đề để tách riêng.",
    ],
    [
        "chưa thể xác nhận việc lưu bản chỉnh sửa. hãy thử lưu lại cùng bản đề.",
        "Chưa xác nhận được kết quả lưu. Hãy thử lưu lại bản chỉnh sửa hiện tại.",
    ],
    [
        "không thể xác nhận việc lưu đề ai. bạn có thể thử lưu lại bộ câu hỏi hiện tại.",
        "Chưa xác nhận được kết quả lưu. Bạn có thể thử lưu lại bộ câu hỏi hiện tại.",
    ],
    [
        "đã hết thời gian theo dõi tác vụ. pdf có thể vẫn đang được xử lý. hãy tiếp tục theo dõi thay vì tải lại tệp.",
        "Tài liệu có thể vẫn đang được xử lý. Hãy tiếp tục theo dõi thay vì tải lại.",
    ],
]);

const AUTH_MESSAGES = new Map<string, string>([
    ["invalid_credentials",
        "Email hoặc mật khẩu không chính xác."],
    ["email_not_confirmed",
        "Vui lòng kiểm tra email để xác nhận tài khoản."],
    ["user_already_exists",
        "Email này đã được đăng ký."],
    ["weak_password",
        "Mật khẩu chưa đáp ứng yêu cầu bảo mật."],
    ["session_not_found", SESSION_MESSAGE],
    ["refresh_token_not_found", SESSION_MESSAGE],
]);

function getDetails(error: unknown): ErrorDetails {
    if (typeof error === "string") {
        return { message: error };
    }

    if (error && typeof error === "object") {
        return error as ErrorDetails;
    }

    return {};
}

/**
 * Convert technical errors into safe user-facing messages.
 *
 * Never display an unknown backend/provider error verbatim.
 * Do not modify the original error or its HTTP status.
 */
export function userErrorMessage(
    error: unknown,
    fallback = "Chưa thể thực hiện thao tác này.",
): string {
    const details = getDetails(error);

    const message =
        typeof details.message === "string"
            ? details.message.trim().toLowerCase()
            : "";

    const knownMessage = EXACT_MESSAGES.get(message);

    if (knownMessage) {
        return knownMessage;
    }

    if (typeof details.code === "string") {
        const authMessage =
            AUTH_MESSAGES.get(details.code);

        if (authMessage) {
            return authMessage;
        }
    }

    if (details.name === "TimeoutError") {
        return TIMEOUT_MESSAGE;
    }

    switch (details.status) {
        case 401:
            return SESSION_MESSAGE;

        case 403:
            return "Bạn không có quyền thực hiện thao tác này.";

        case 404:
            return "Không tìm thấy nội dung được yêu cầu. Hãy tải lại danh sách.";

        case 413:
            return "Tệp quá lớn. Vui lòng chọn một tệp có dung lượng nhỏ hơn.";

        case 415:
            return "Định dạng tệp chưa được hỗ trợ.";

        case 429:
            return "Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.";

        case 502:
        case 503:
            return UNAVAILABLE_MESSAGE;

        case 504:
            return TIMEOUT_MESSAGE;

        default:
            return fallback;
    }
}

/**
 * A confirmed PDF processing failure is different
 * from a temporary failure to retrieve its progress.
 */
export function uploadFailureMessage(job: {
    error_status: number | null;
    error: string | null;
    phase: string;
}): string {
    const message = (job.error ?? "").toLowerCase();

    if (
        message.includes("queue is full") ||
        message.includes("hàng đợi") ||
        message.includes("giới hạn số yêu cầu")
    ) {
        return "Hệ thống đang xử lý nhiều tài liệu. Vui lòng thử lại sau.";
    }

    if (
        message.includes("không nhận diện được văn bản")
    ) {
        return "Không thể đọc nội dung trong PDF. Hãy kiểm tra chất lượng tài liệu hoặc chọn một bản rõ hơn.";
    }

    if (
        job.phase === "sqlite_save" ||
        job.phase === "cloud_save"
    ) {
        return "Chưa thể lưu đề thi. Hãy kiểm tra lịch sử đề thi trước khi tải lại tài liệu.";
    }

    if (job.error_status === 504) {
        return "Quá trình xử lý tài liệu mất nhiều thời gian hơn dự kiến. Vui lòng kiểm tra lịch sử đề thi trước khi tải lại.";
    }

    if (
        job.error_status === 502 ||
        job.error_status === 503
    ) {
        return "Dịch vụ xử lý tài liệu hiện chưa khả dụng. Vui lòng thử lại sau.";
    }

    if (job.error_status === 422) {
        return "Chưa thể xử lý nội dung trong tài liệu này. Hãy kiểm tra PDF hoặc chọn tài liệu khác.";
    }

    if (job.error_status === 403) {
        return "Bạn không có quyền xử lý tài liệu này.";
    }

    return "Chưa thể xử lý tài liệu. Vui lòng kiểm tra lịch sử đề thi trước khi thử lại.";
}