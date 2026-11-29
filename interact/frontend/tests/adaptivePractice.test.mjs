import assert from "node:assert/strict";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const USER_ID =
    "11111111-1111-4111-8111-111111111111";

const DOCUMENT_ID =
    "22222222-2222-4222-8222-222222222222";

function makeSyllabus() {
    return {
        document_id: DOCUMENT_ID,
        title: "Database Systems",
        subject: "Information Technology",
        source_file: "Database.pdf",
        processing_status: "ready",
        created_at: "2026-11-29T00:00:00Z",
        updated_at: "2026-11-29T00:00:00Z",
        metadata: {},
    };
}

function makeQuestion() {
    return {
        question:
            "Cho truy vấn sau.\n\n" +
            "```sql\n" +
            "SELECT * FROM students\n" +
            "WHERE score < 5;\n" +
            "```",

        options: [
            {
                label: "A",
                content: "Lấy sinh viên có điểm dưới 5",
            },
            {
                label: "B",
                content: "Lấy tất cả sinh viên",
            },
            {
                label: "C",
                content: "Xóa dữ liệu",
            },
            {
                label: "D",
                content: "Không có kết quả",
            },
        ],

        correct_answer_index: 0,

        correct_answer: "A",

        explanation:
            "Điều kiện WHERE lọc các bản ghi.",

        difficulty: "medium",

        grounding_type:
            "source_supported",

        source_references: [
            {
                chunk_id: "chunk-1",
                source_pages: [2, 4],
            },
        ],
    };
}

function makeGenerationResult() {
    return {
        document_id: DOCUMENT_ID,

        document_title:
            "Database Systems",

        topic: "SQL WHERE",

        status: "generated",

        message: null,

        questions: [
            makeQuestion(),
        ],
    };
}

test(
    "Adaptive RAG and Unified Quiz Session integration",
    async (t) => {
        const server = await createServer({
            configFile: false,
            envFile: false,

            server: {
                middlewareMode: true,
                ws: false,
            },

            oxc: {
                jsx: {
                    runtime: "automatic",
                },
            },
        });

        t.after(() => server.close());

        const api =
            await server.ssrLoadModule(
                "/src/services/api.ts",
            );

        const aiExam =
            await server.ssrLoadModule(
                "/src/services/aiExam.ts",
            );

        api.configureAuthenticatedApi(
            async () => "Bearer mock-user",
        );

        await t.test(
            "loads the authenticated caller's attempts and groups exams",
            async (t) => {
                const attempts = [
                    {
                        exam_id: "a",
                        exam_title: "SQL",
                        score: 50,
                        completed_at: 100,
                    },
                    {
                        exam_id: "b",
                        exam_title: "Logic",
                        score: 100,
                        completed_at: 200,
                    },
                    {
                        exam_id: "a",
                        exam_title: "SQL",
                        score: 80,
                        completed_at: 300,
                        answers: {
                            private: true,
                        },
                    },
                ];

                const fetch =
                    t.mock.method(
                        globalThis,
                        "fetch",
                        async (url, options) => {
                            assert.equal(
                                new URL(url).pathname,
                                "/api/attempts",
                            );

                            assert.equal(
                                options.headers.get(
                                    "Authorization",
                                ),
                                "Bearer mock-user",
                            );

                            return Response.json({
                                success: true,
                                data: attempts,
                            });
                        },
                    );

                assert.deepEqual(
                    await api.getAttemptedExams(),
                    [
                        {
                            id: "a",
                            title: "SQL",
                            attemptCount: 2,
                            latestScore: 80,
                            latestCompletedAt: 300,
                        },
                        {
                            id: "b",
                            title: "Logic",
                            attemptCount: 1,
                            latestScore: 100,
                            latestCompletedAt: 200,
                        },
                    ],
                );

                assert.equal(
                    fetch.mock.callCount(),
                    1,
                );
            },
        );

        await t.test(
            "handles empty history and HTTP failures",
            async (t) => {
                const fetch =
                    t.mock.method(
                        globalThis,
                        "fetch",
                        async () =>
                            Response.json({
                                success: true,
                                data: [],
                            }),
                    );

                assert.deepEqual(
                    await api.getAttemptedExams(),
                    [],
                );

                fetch.mock.mockImplementation(
                    async () =>
                        Response.json(
                            {
                                detail: "Unavailable",
                            },
                            {
                                status: 502,
                            },
                        ),
                );

                await assert.rejects(
                    api.getAttemptedExams(),
                    {
                        status: 502,
                        message: "Unavailable",
                    },
                );
            },
        );

        await t.test(
            "generates with and without learning history",
            async (t) => {
                const request = {
                    topic: "SQL WHERE",
                    question_count: 1,
                    difficulty: "medium",
                    language: "vi",
                };

                const calls = [];

                const result =
                    makeGenerationResult();

                const fetch =
                    t.mock.method(
                        globalThis,
                        "fetch",
                        async (url, options) => {
                            assert.equal(
                                new URL(url).pathname,
                                `/api/syllabi/${DOCUMENT_ID}/generate`,
                            );

                            assert.equal(
                                options.headers.get(
                                    "Authorization",
                                ),
                                "Bearer mock-user",
                            );

                            calls.push(
                                JSON.parse(options.body),
                            );

                            return Response.json({
                                success: true,
                                data: result,
                            });
                        },
                    );

                assert.deepEqual(
                    await api.generateSyllabusQuestions(
                        DOCUMENT_ID,
                        request,
                    ),
                    result,
                );

                assert.deepEqual(
                    await api.generateSyllabusQuestions(
                        DOCUMENT_ID,
                        {
                            ...request,
                            exam_id: "selected-exam",
                        },
                    ),
                    result,
                );

                await api.generateSyllabusQuestions(
                    DOCUMENT_ID,
                    request,
                );

                assert.deepEqual(
                    calls,
                    [
                        request,
                        {
                            ...request,
                            exam_id: "selected-exam",
                        },
                        request,
                    ],
                );

                fetch.mock.mockImplementation(
                    async () =>
                        Response.json(
                            {
                                detail: "Exam not found.",
                            },
                            {
                                status: 404,
                            },
                        ),
                );

                await assert.rejects(
                    api.generateSyllabusQuestions(
                        DOCUMENT_ID,
                        {
                            ...request,
                            exam_id: "selected-exam",
                        },
                    ),
                    {
                        status: 404,
                        message: "Exam not found.",
                    },
                );
            },
        );

        await t.test(
            "converts generated questions into a shared exam bundle",
            () => {
                const result =
                    makeGenerationResult();

                const draft =
                    aiExam.createAiExamDraft(
                        result,
                        makeSyllabus(),
                        USER_ID,
                    );

                assert.equal(
                    draft.ownerId,
                    USER_ID,
                );

                assert.ok(
                    draft.exam.id.startsWith("ai-"),
                );

                assert.equal(
                    draft.exam.source_path,
                    null,
                );

                assert.equal(
                    draft.exam.extra.origin,
                    "rag",
                );

                assert.equal(
                    draft.questions.length,
                    1,
                );

                const question =
                    draft.questions[0];

                assert.equal(
                    question.type,
                    "mcp",
                );

                assert.equal(
                    question.question_id,
                    1,
                );

                assert.equal(
                    question.multiple_choice,
                    false,
                );

                assert.equal(
                    question.question_content[0].value,
                    result.questions[0].question,
                );

                assert.equal(
                    question.mcp_options.length,
                    4,
                );

                assert.deepEqual(
                    question.mcp_options
                        .filter(
                            (option) => option.is_correct,
                        )
                        .map(
                            (option) => option.label,
                        ),
                    ["A"],
                );

                assert.match(
                    question.explanation_content[0].value,
                    /Trang tham chiếu: 2, 4/,
                );

                assert.deepEqual(
                    draft.exam.extra.rag_v1
                        .questions[0]
                        .source_references,
                    result.questions[0].source_references,
                );
            },
        );

        await t.test(
            "preserves shuffled correct-answer labels",
            () => {
                const result =
                    makeGenerationResult();

                const question =
                    result.questions[0];

                question.correct_answer_index = 2;

                question.correct_answer = "C";

                const draft =
                    aiExam.createAiExamDraft(
                        result,
                        makeSyllabus(),
                        USER_ID,
                    );

                assert.deepEqual(
                    draft.questions[0].mcp_options
                        .filter(
                            (option) => option.is_correct,
                        )
                        .map(
                            (option) => option.label,
                        ),
                    ["C"],
                );
            },
        );

        await t.test(
            "rejects inconsistent answer metadata",
            () => {
                const result =
                    makeGenerationResult();

                result.questions[0]
                    .correct_answer = "B";

                assert.throws(
                    () =>
                        aiExam.createAiExamDraft(
                            result,
                            makeSyllabus(),
                            USER_ID,
                        ),
                    /không nhất quán/,
                );
            },
        );

        await t.test(
            "renders AI code and HTML-like text through the shared renderer",
            async () => {
                const {
                    QuestionContent,
                } = await server.ssrLoadModule(
                    "/src/components/quiz/QuestionContent.tsx",
                );

                const long =
                    "column_".repeat(80);

                const content =
                    "Cho truy vấn sau (π ≥ 2).\n\n" +
                    "```sql\n" +
                    `SELECT '${long}'\n` +
                    "WHERE n < 2;\n" +
                    "```\n\n" +
                    "Giải thích <script>alert(1)</script>";

                const html =
                    renderToStaticMarkup(
                        createElement(
                            QuestionContent,
                            {
                                content,
                            },
                        ),
                    );

                assert.match(
                    html,
                    /<code\b/,
                );

                assert.match(
                    html,
                    /overflow-x-auto/,
                );

                const plain =
                    html.replace(
                        /<[^>]+>/g,
                        "",
                    );

                assert.ok(
                    plain.includes("SELECT"),
                );

                assert.ok(
                    plain.includes("WHERE"),
                );

                assert.ok(
                    plain.includes(long),
                );

                assert.ok(
                    plain.includes("&lt;"),
                );

                assert.ok(
                    !html.includes("<script>"),
                );

                assert.ok(
                    html.includes("&lt;script&gt;"),
                );
            },
        );
    },
);