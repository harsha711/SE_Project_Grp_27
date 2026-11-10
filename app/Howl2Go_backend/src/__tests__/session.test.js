import { describe, test, afterEach, jest } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";

// app.js reads its settings on import, so each case loads a fresh copy
const openStores = [];
const loadApp = async (env) => {
    Object.assign(process.env, env);
    let app;
    await jest.isolateModulesAsync(async () => {
        const loaded = await import("../app.js");
        app = loaded.default;
        openStores.push(loaded.sessionStore);
    });
    return app;
};

const sessionCookie = (response) =>
    (response.headers["set-cookie"] || []).find((c) => c.startsWith("howl2go.sid="));

describe("Session cookie in production", () => {
    const originalNodeEnv = process.env.NODE_ENV;

    afterEach(async () => {
        process.env.NODE_ENV = originalNodeEnv;
        delete process.env.SESSION_COOKIE_SECURE;
        // Each copy of the app opens its own session store connection
        await Promise.all(openStores.splice(0).map((store) => store.close()));
    });

    test("is secure by default, so it is not sent over plain HTTP", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await request(app).get("/");

        assert.equal(response.status, 200);
        assert.equal(sessionCookie(response), undefined);
    });

    test("ignores X-Forwarded-Proto, since no proxy in front of the backend is trusted", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await request(app).get("/").set("X-Forwarded-Proto", "https");

        assert.equal(response.status, 200);
        assert.equal(sessionCookie(response), undefined);
    });

    test("works over plain HTTP when SESSION_COOKIE_SECURE=false", async () => {
        const app = await loadApp({ NODE_ENV: "production", SESSION_COOKIE_SECURE: "false" });
        const response = await request(app).get("/");

        const cookie = sessionCookie(response);
        assert.ok(cookie, "expected a session cookie");
        assert.doesNotMatch(cookie, /; Secure/);
        assert.match(cookie, /SameSite=Lax/);
    });
});
