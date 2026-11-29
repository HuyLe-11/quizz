import {
    BrowserRouter,
    Link,
    Navigate,
    Route,
    Routes,
    useLocation,
    useParams,
} from "react-router-dom";

import {
    QuizProvider,
    ThemeProvider,
} from "./contexts/AppProviders";

import { AuthProvider } from "./contexts/AuthProvider";
import { useAuth } from "./contexts/AuthContext";

import { Header } from "./components/layout/Header";

import { AuthPage } from "./pages/AuthPage";
import { HomePage } from "./pages/HomePage";
import { QuizPage } from "./pages/QuizPage";
import { StatsPage } from "./pages/StatsPage";
import { AttemptReview } from "./pages/AttemptReview";
import { HistoryPage } from "./pages/HistoryPage";
import { ExamPreviewPage } from "./pages/ExamPreviewPage";
import { AIPracticePage } from "./pages/AIPracticePage";
import { ManualExamEditorPage } from "./pages/ManualExamEditorPage";
import { ParserPreviewPage } from "./pages/ParserPreviewPage";

import {
    configureAuthenticatedApi,
} from "./services/api";

import {
    requireSupabase,
} from "./services/supabase";

configureAuthenticatedApi(async () => {
    const {
        data: { session },
        error,
    } = await requireSupabase().auth.getSession();

    if (error) {
        throw new Error(
            "Could not get authentication session.",
            { cause: error },
        );
    }

    if (!session?.access_token) {
        throw new Error(
            "Authentication required.",
        );
    }

    return `Bearer ${session.access_token}`;
});

const parserPreviewEnabled =
    import.meta.env.DEV &&
    import.meta.env.VITE_PARSER_PREVIEW === "1";

function ExamPreviewWorkspace() {
    const { examId } = useParams<{
        examId: string;
    }>();

    if (!examId) {
        return <ExamPreviewPage />;
    }

    return (
        <>
            <div className="mx-auto max-w-5xl px-6 pt-6">

                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4">

                    <div>
                        <p className="text-sm font-semibold text-[var(--color-text)]">
                            Cần chỉnh sửa kết quả nhận diện?
                        </p>

                        <p className="mt-1 text-xs text-[var(--color-text-secondary)]">
                            Sửa nội dung, đáp án, tách hoặc
                            gộp câu hỏi mà không cần tải lại tài liệu.
                        </p>
                    </div>

                    <Link
                        to={`/exams/${encodeURIComponent(examId)}/edit`}
                        className="inline-flex items-center gap-2 rounded-lg border border-[var(--color-primary)] px-4 py-2 text-sm font-semibold text-[var(--color-primary)] hover:bg-[var(--color-primary-light)]"
                    >
                        <svg
                            className="h-4 w-4"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth={1.8}
                            strokeLinecap="round"
                            strokeLinejoin="round"
                        >
                            <path d="M12 20h9" />
                            <path d="m16.5 3.5 4 4L9 19l-5 1 1-5Z" />
                        </svg>

                        Chỉnh sửa câu hỏi
                    </Link>
                </div>
            </div>

            <ExamPreviewPage />
        </>
    );
}

function ApplicationRoutes() {
    const { user, loading } = useAuth();

    const location = useLocation();

    if (loading) {
        return (
            <div
                role="status"
                className="flex min-h-screen items-center justify-center bg-[var(--color-bg)] text-[var(--color-text-secondary)]"
            >
                Đang kiểm tra phiên đăng nhập...
            </div>
        );
    }

    if (!user) {
        const returnPath =
            location.pathname + location.search;

        return (
            <Routes>
                <Route
                    path="/login"
                    element={<AuthPage mode="login" />}
                />

                <Route
                    path="/register"
                    element={<AuthPage mode="register" />}
                />

                <Route
                    path="*"
                    element={
                        <Navigate
                            to="/login"
                            replace
                            state={{ from: returnPath }}
                        />
                    }
                />
            </Routes>
        );
    }

    return (
        <QuizProvider key={user.id}>

            <div className="min-h-screen bg-[var(--color-bg)] transition-colors duration-200">

                <Header />

                <main className="pt-16">
                    <Routes>

                        <Route
                            path="/"
                            element={<HomePage />}
                        />

                        <Route
                            path="/quiz/:examId"
                            element={<QuizPage />}
                        />

                        {parserPreviewEnabled && (
                            <Route
                                path="/parser-preview"
                                element={<ParserPreviewPage />}
                            />
                        )}

                        <Route
                            path="/stats"
                            element={<StatsPage />}
                        />

                        <Route
                            path="/attempt/:attemptId"
                            element={<AttemptReview />}
                        />

                        <Route
                            path="/history"
                            element={<HistoryPage />}
                        />

                        <Route
                            path="/ai-practice"
                            element={<AIPracticePage />}
                        />

                        <Route
                            path="/exams/:examId"
                            element={<ExamPreviewWorkspace />}
                        />

                        <Route
                            path="/exams/:examId/edit"
                            element={<ManualExamEditorPage />}
                        />

                        <Route
                            path="*"
                            element={
                                <Navigate
                                    to="/"
                                    replace
                                />
                            }
                        />
                    </Routes>
                </main>
            </div>
        </QuizProvider>
    );
}

export default function App() {
    return (
        <ThemeProvider>
            <AuthProvider>
                <BrowserRouter>
                    <ApplicationRoutes />
                </BrowserRouter>
            </AuthProvider>
        </ThemeProvider>
    );
}