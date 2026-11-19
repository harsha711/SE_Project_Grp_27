import { test, expect, jest, beforeEach } from "@jest/globals";
import request from "supertest";
import session from "express-session";

// These validation/error paths never query application data. Use an in-memory
// session store so importing the app cannot open a MongoDB connection either.
// Real session persistence remains covered by cart/food integration suites.
jest.unstable_mockModule("connect-mongo", () => ({
    default: { create: () => new session.MemoryStore() },
}));

const { default: app } = await import("../app.js");
const { llmService, ProviderUnavailableError } = await import("../services/llm.service.js");

// A real-provider smoke test is available through npm run test:live:groq.
let parseQuery;

beforeEach(() => {
    parseQuery = jest.spyOn(llmService, "parseQuery").mockResolvedValue({
        success: true,
        criteria: {},
        rawResponse: "{}",
    });
});

test.each([
    ["missing query", {}],
    ["missing body", undefined],
    ["blank query", { query: "   " }],
    ["empty query", { query: "" }],
    ["null query", { query: null }],
    ["non-string query", { query: 123 }],
])("POST /api/food/recommend rejects %s before calling the LLM", async (_name, body) => {
    const response = await request(app)
        .post("/api/food/recommend")
        .send(body)
        .expect(400);

    expect(response.body.success).toBe(false);
    expect(parseQuery).not.toHaveBeenCalled();
});

test("POST /api/food/recommend returns 400 when the LLM yields no criteria", async () => {
    const response = await request(app)
        .post("/api/food/recommend")
        .send({ query: "Random text" })
        .expect(400);

    expect(response.body.success).toBe(false);
    expect(response.body.error).toBe("No nutritional criteria found");
    expect(parseQuery).toHaveBeenCalledTimes(1);
    expect(parseQuery).toHaveBeenCalledWith("Random text");
});

test("POST /api/food/recommend returns a JSON error when the LLM fails", async () => {
    parseQuery.mockRejectedValue(new Error("Provider unavailable"));

    const response = await request(app)
        .post("/api/food/recommend")
        .send({ query: "low calorie" })
        .expect(500);

    expect(response.body.success).toBe(false);
    expect(response.body.error).toBe("Failed to parse query");
    expect(parseQuery).toHaveBeenCalledWith("low calorie");
});

test('temporary provider failures return a safe retryable 503 on repeated calls', async () => {
    parseQuery.mockRejectedValue(new ProviderUnavailableError(new Error('private upstream headers')));
    for (let attempt = 0; attempt < 2; attempt++) {
        const response = await request(app).post('/api/food/recommend')
            .send({ query: 'low calorie' }).expect(503);
        expect(response.body.success).toBe(false);
        expect(response.body.message).toContain('temporarily unavailable');
        expect(JSON.stringify(response.body)).not.toContain('private');
    }
});
