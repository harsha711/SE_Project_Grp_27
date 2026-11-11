import test from "node:test";
import assert from "node:assert/strict";
import { config } from "../config/env.js";
import { llmService } from "../services/llm.service.js";

// Explicitly opt in with npm run test:live:groq. This contacts the real provider
// and may consume API quota. It does not connect to MongoDB or start the app.
test("Groq parses a food query into usable nutritional criteria", { timeout: 30000 }, async () => {
    if (!config.groq.apiKey?.trim()) {
        throw new Error("Set GROQ_API_KEY to run the live Groq smoke test");
    }

    const result = await llmService.parseQuery("Find a meal under 500 calories");

    assert.equal(result.success, true);
    assert.equal(typeof result.rawResponse, "string");
    assert.ok(Number.isFinite(result.criteria.calories?.max));
    assert.ok(result.criteria.calories.max > 0 && result.criteria.calories.max <= 500);
});
