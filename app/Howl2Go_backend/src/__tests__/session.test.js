import { describe, test, afterEach, jest } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";

// app.js reads its settings on import, so each case loads a fresh copy
const loadApp = async (env) => {
    Object.assign(process.env, env);
    let app;
    await jest.isolateModulesAsync(async () => {
        app = (await import("../app.js")).default;
    });
    return app;
};

const sessionCookie = (response) =>
    (response.headers["set-cookie"] || []).find((c) => c.startsWith("howl2go.sid="));

describe("Session cookie in production", () => {
    const originalNodeEnv = process.env.NODE_ENV;

    afterEach(() => {
        process.env.NODE_ENV = originalNodeEnv;
        delete process.env.SESSION_COOKIE_SECURE;
    });

    test("is secure by default, so it is not sent over plain HTTP", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await request(app).get("/");

        assert.equal(response.status, 200);
        assert.equal(sessionCookie(response), undefined);

        // The same app sets it behind HTTPS, so the missing cookie above comes from the secure flag
        const viaHttps = await request(app).get("/").set("X-Forwarded-Proto", "https");
        assert.ok(sessionCookie(viaHttps), "expected a session cookie behind HTTPS");
    });

    test("is set as secure behind a proxy that terminates HTTPS", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await request(app).get("/").set("X-Forwarded-Proto", "https");

        const cookie = sessionCookie(response);
        assert.ok(cookie, "expected a session cookie");
        assert.match(cookie, /; Secure/);
        assert.match(cookie, /SameSite=None/);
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
