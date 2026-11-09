import { test, expect, jest, beforeAll, beforeEach, afterAll } from "@jest/globals";
import request from "supertest";
import mongoose from "mongoose";
import app from "../app.js";
import connectDB from "../config/database.js";
import { llmService } from "../services/llm.service.js";

// Exercise the real route and middleware with MongoDB, but never call Groq.
// A real-provider smoke test is available through npm run test:live:groq.
let parseQuery;

beforeAll(async () => {
    await connectDB();
});

beforeEach(() => {
    parseQuery = jest.spyOn(llmService, "parseQuery").mockResolvedValue({
        success: true,
        criteria: {},
        rawResponse: "{}",
    });
});

afterAll(async () => {
    await mongoose.connection.close();
});

test.each([
    ["missing query", {}],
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
