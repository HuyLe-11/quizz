import {
    useReducer,
    useRef,
    useCallback,
    useEffect,
    useState,
    type ReactNode,
} from "react";

import type {
    Exam,
    Question,
    QuizState,
    QuizSessionSettings,
    UserAnswer,
} from "../types/types";

import { QuizContext } from "./QuizContext";
import {
    buildSessionExam,
    canCheckAnswer,
    shouldRevealAutomatically,
} from "../utils/quizSession";
import { ThemeContext, type Theme } from "./ThemeContext";

import {
    checkQuestionCorrectness,
    isQuestionComplete,
    canGradeQuestion,
    StatsService,
} from "../services/stats";

import { MOCK_SUBJECTS } from "../data/mockData";
import { saveQuizAttempt } from "../services/api";

type QuizAction =
    | {
        type: "START_QUIZ";
        exam: Exam;
        settings: QuizSessionSettings;
        startTime: number;
    }
    | { type: "CHECK_ANSWER"; questionId: number }
    | { type: "SET_QUESTION_INDEX"; index: number }
    | { type: "SET_ANSWER"; questionId: number; answer: UserAnswer }
    | { type: "SUBMIT_QUIZ" }
    | {
    type: "UPDATE_QUESTION";
    examId: string;
    recordId: string;
    patch: Partial<Question>;
}
    | { type: "RESET_QUIZ" };

const initialState: QuizState = {
    settings: null,
    deadline: null,
    checked_questions: {},
    exam: null,
    current_index: 0,
    answers: {},
    is_submitted: false,
    start_time: null,
};

function quizReducer(
    state: QuizState,
    action: QuizAction,
): QuizState {
    switch (action.type) {
        case "START_QUIZ":
            return {
                ...initialState,
                exam: action.exam,
                start_time: action.startTime,
                settings: action.settings,
                deadline:
                    action.settings.durationMinutes === null
                        ? null
                        : action.startTime +
                          action.settings.durationMinutes * 60_000,
            };

        case "SET_QUESTION_INDEX":
            return {
                ...state,
                current_index: action.index,
            };

        case "SET_ANSWER": {
            if (
                state.is_submitted ||
                state.checked_questions[action.questionId]
            ) {
                return state;
            }

            const question = state.exam?.questions.find(
                (q) => q.question_id === action.questionId,
            );

            if (!question) return state;

            const reveal =
                state.settings?.feedbackMode === "instant" &&
                shouldRevealAutomatically(question) &&
                canCheckAnswer(question, action.answer);

            return {
                ...state,
                answers: {
                    ...state.answers,
                    [action.questionId]: action.answer,
                },
                checked_questions: reveal
                    ? {
                        ...state.checked_questions,
                        [action.questionId]: true,
                    }
                    : state.checked_questions,
            };
        }

        case "CHECK_ANSWER": {
            if (
                state.is_submitted ||
                state.settings?.feedbackMode !== "instant" ||
                state.checked_questions[action.questionId]
            ) {
                return state;
            }

            const question = state.exam?.questions.find(
                (q) => q.question_id === action.questionId,
            );

            if (
                !question ||
                !canCheckAnswer(
                    question,
                    state.answers[action.questionId],
                )
            ) {
                return state;
            }

            return {
                ...state,
                checked_questions: {
                    ...state.checked_questions,
                    [action.questionId]: true,
                },
            };
        }

        case "SUBMIT_QUIZ":
            return {
                ...state,
                is_submitted: true,
            };

        case "UPDATE_QUESTION":
            if (!state.exam || state.exam.id !== action.examId) {
                return state;
            }

            return {
                ...state,
                exam: {
                    ...state.exam,
                    questions: state.exam.questions.map((q) =>
                        q.question_record_id === action.recordId
                            ? { ...q, ...action.patch }
                            : q,
                    ),
                },
            };

        case "RESET_QUIZ":
            return initialState;
    }
}

export function QuizProvider({
                                 children,
                             }: {
    children: ReactNode;
}) {
    const [state, dispatch] = useReducer(
        quizReducer,
        initialState,
    );

    const submittedRef = useRef(false);

    const startQuiz = useCallback((
        exam: Exam,
        settings: QuizSessionSettings,
    ) => {
        const sessionExam = buildSessionExam(exam, settings);

        submittedRef.current = false;

        dispatch({
            type: "START_QUIZ",
            exam: sessionExam,
            settings,
            startTime: Date.now(),
        });
    }, []);

    const checkAnswer = useCallback(
        (questionId: number) => {
            if (
                state.deadline !== null &&
                Date.now() >= state.deadline
            ) return;

            dispatch({
                type: "CHECK_ANSWER",
                questionId,
            });
        },
        [state.deadline],
    );

    const goToQuestion = useCallback((index: number) => {
        dispatch({
            type: "SET_QUESTION_INDEX",
            index,
        });
    }, []);

    const setAnswer = useCallback(
        (questionId: number, answer: UserAnswer) => {
            if (
                state.deadline !== null &&
                Date.now() >= state.deadline
            ) return;

            dispatch({
                type: "SET_ANSWER",
                questionId,
                answer,
            });
        },
        [state.deadline],
    );

    const updateQuestion = useCallback(
        (
            examId: string,
            recordId: string,
            patch: Partial<Question>,
        ) => {
            dispatch({
                type: "UPDATE_QUESTION",
                examId,
                recordId,
                patch,
            });
        },
        [],
    );

    const resetQuiz = useCallback(() => {
        dispatch({ type: "RESET_QUIZ" });
    }, []);

    const submitQuiz = useCallback(() => {
        if (
            !state.exam ||
            state.is_submitted ||
            submittedRef.current
        ) {
            return;
        }

        submittedRef.current = true;

        const exam = state.exam;

        const question_results = exam.questions.map((q) => ({
            question_id: q.question_id,
            type: q.type,
            is_graded: canGradeQuestion(q),
            is_correct: checkQuestionCorrectness(
                q,
                state.answers[q.question_id],
            ),
        }));

        const correct_answers_count =
            question_results.filter((q) => q.is_correct).length;

        const total_questions = question_results.length;
        const gradedCount = question_results.filter((q) => q.is_graded).length;

        const score = gradedCount
            ? Math.round(
                (100 * correct_answers_count) / gradedCount,
            )
            : 0;

        const time_spent = state.start_time
            ? Math.max(
                0,
                Math.round((
                    Math.min(
                        Date.now(),
                        state.deadline ?? Infinity,
                    ) - state.start_time
                ) / 1000),
            )
            : 0;

        const subject = MOCK_SUBJECTS.find(
            (item) => item.id === exam.subject_id,
        );

        const result = {
            score,
            total_questions,
            correct_answers_count,
            time_spent,
            answers: state.answers,
            question_results,
        };

        if (state.settings?.saveProgress !== false) {
            try {
                StatsService.saveAttempt({
                    ...result,
                    exam_id: exam.id,
                    exam_title: exam.title,
                    subject_id: exam.subject_id,
                    subject_name: subject?.name ?? "Chưa xác định",
                });
            } catch (error) {
                console.error("Could not save local attempt:", error);
            }

            if (!exam.id.startsWith("exam-")) {
                void saveQuizAttempt(exam.id, {
                    ...result,
                    completed_at: Date.now(),
                }).catch((error) => {
                    console.error("Could not save cloud attempt:", error);
                });
            }
        }

        dispatch({ type: "SUBMIT_QUIZ" });
    }, [state]);

    const nextQuestion = useCallback(() => {
        if (
            !state.exam ||
            state.current_index + 1 >= state.exam.questions.length
        ) {
            return false;
        }

        dispatch({
            type: "SET_QUESTION_INDEX",
            index: state.current_index + 1,
        });

        return true;
    }, [state.exam, state.current_index]);

    const prevQuestion = useCallback(() => {
        if (state.current_index <= 0) {
            return false;
        }

        dispatch({
            type: "SET_QUESTION_INDEX",
            index: state.current_index - 1,
        });

        return true;
    }, [state.current_index]);

    return (
        <QuizContext.Provider
            value={{
                state,
                startQuiz,
                checkAnswer,
                goToQuestion,
                setAnswer,
                submitQuiz,
                resetQuiz,
                updateQuestion,
                nextQuestion,
                prevQuestion,
                currentQuestion:
                    state.exam?.questions[state.current_index] ?? null,
                answeredCount: state.exam?.questions.filter((q) => isQuestionComplete(q, state.answers[q.question_id])).length ?? 0,
            }}
        >
            {children}
        </QuizContext.Provider>
    );
}

const THEME_KEY = "quiz-app-theme";

function getInitialTheme(): Theme {
    const stored = localStorage.getItem(THEME_KEY);

    if (stored === "light" || stored === "dark") {
        return stored;
    }

    return window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";
}

export function ThemeProvider({
                                  children,
                              }: {
    children: ReactNode;
}) {
    const [theme, setTheme] =
        useState<Theme>(getInitialTheme);

    useEffect(() => {
        document.documentElement.classList.remove(
            "light",
            "dark",
        );

        document.documentElement.classList.add(theme);

        localStorage.setItem(THEME_KEY, theme);
    }, [theme]);

    const toggleTheme = useCallback(() => {
        setTheme((prev) => prev === "light" ? "dark" : "light");
    }, []);

    return (
        <ThemeContext.Provider value={{ theme, toggleTheme }}>
            {children}
        </ThemeContext.Provider>
    );
}