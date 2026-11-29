import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("AI Practice API contracts and question rendering", async (t) => {
    const server = await createServer({ configFile: false, envFile: false, server: { middlewareMode: true, ws: false }, oxc: { jsx: { runtime: "automatic" } } });
    t.after(() => server.close());
    const api = await server.ssrLoadModule("/src/services/api.ts");
    api.configureAuthenticatedApi(async () => "Bearer mock-user");

    await t.test("loads the caller's attempts and groups exams with their latest score", async (t) => {
        const attempts = [
            { exam_id: "a", exam_title: "SQL", score: 50, completed_at: 100 },
            { exam_id: "b", exam_title: "Logic", score: 100, completed_at: 200 },
            { exam_id: "a", exam_title: "SQL", score: 80, completed_at: 300, answers: { private: true } },
        ];
        const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
            assert.equal(new URL(url).pathname, "/api/attempts");
            assert.equal(options.headers.get("Authorization"), "Bearer mock-user");
            return Response.json({ success: true, data: attempts });
        });
        assert.deepEqual(await api.getAttemptedExams(), [
            { id: "a", title: "SQL", attemptCount: 2, latestScore: 80, latestCompletedAt: 300 },
            { id: "b", title: "Logic", attemptCount: 1, latestScore: 100, latestCompletedAt: 200 },
        ]);
        assert.equal(fetch.mock.callCount(), 1);
    });

    await t.test("handles empty history and exposes HTTP failures", async (t) => {
        const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ success: true, data: [] }));
        assert.deepEqual(await api.getAttemptedExams(), []);
        fetch.mock.mockImplementation(async () => Response.json({ detail: "Unavailable" }, { status: 502 }));
        await assert.rejects(api.getAttemptedExams(), { status: 502, message: "Unavailable" });
    });

    await t.test("generates with and without exam_id while keeping responses unchanged", async (t) => {
        const request = { topic: "SQL JOIN", question_count: 5, difficulty: "medium", language: "vi" };
        const calls = [];
        const result = { status: "generated", questions: [] };
        const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
            assert.equal(new URL(url).pathname, "/api/syllabi/document/generate");
            assert.equal(options.headers.get("Authorization"), "Bearer mock-user");
            calls.push(JSON.parse(options.body));
            return Response.json({ success: true, data: result });
        });
        assert.deepEqual(await api.generateSyllabusQuestions("document", request), result);
        await api.generateSyllabusQuestions("document", { ...request, exam_id: "a" });
        await api.generateSyllabusQuestions("document", request);
        assert.deepEqual(calls, [request, { ...request, exam_id: "a" }, request]);

        fetch.mock.mockImplementation(async () => Response.json({ detail: "Exam not found." }, { status: 404 }));
        await assert.rejects(api.generateSyllabusQuestions("document", { ...request, exam_id: "a" }), {
            status: 404, message: "Exam not found.",
        });
    });

    await t.test("renders multiline SQL and explanations as safe, wrapping text", async () => {
        const { QuestionResultCard } = await server.ssrLoadModule("/src/pages/AIPracticePage.tsx");
        const long = "column_".repeat(80);
        const html = renderToStaticMarkup(createElement(QuestionResultCard, {
            index: 0,
            selectedAnswer: 1,
            onSelect() {},
            question: {
                question: "Cho truy vấn sau (π ≥ 2).\n\n```sql\nSELECT '" + long + "'\nWHERE n < 2;\n```",
                options: ["Đúng", "Sai", "Không rõ", "Không chạy"].map((content, index) => ({ label: "ABCD"[index], content })),
                correct_answer_index: 0,
                correct_answer: "A",
                explanation: "Dòng đầu\nDòng sau <script>alert(1)</script>",
                grounding_type: "syllabus_aligned",
                source_references: [{ chunk_id: "chunk", source_pages: [2, 4] }],
            },
        }));
        assert.match(html, /whitespace-pre-wrap \[overflow-wrap:anywhere\]/);
        assert.match(html, /<code[^>]*>SELECT[^\n]*\nWHERE n &lt; 2;/);
        assert.match(html, /π ≥ 2/);
        assert.ok(html.includes(long));
        assert.ok(html.includes("Dòng đầu\nDòng sau &lt;script&gt;"));
        assert.ok(html.includes("Chưa chính xác. Đáp án: A."));
        assert.match(html, /Trang nguồn: <\/span>2, 4/);
        assert.ok(!html.includes("<script>"));
    });
});
