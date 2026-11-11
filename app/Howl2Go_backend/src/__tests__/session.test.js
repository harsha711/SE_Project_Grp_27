import { describe, test, afterEach, jest } from "@jest/globals";
import assert from "node:assert/strict";
import http from "node:http";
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

// A cart route that answers (400, invalid ID) before any database query
const cartRequest = (app) => request(app).patch("/api/cart/items/x").send({ quantity: 1 });

const originalNodeEnv = process.env.NODE_ENV;

// supertest connects over plain HTTP, so this marks the socket the way an HTTPS server would.
// Express and express-session both read socket.encrypted to tell an HTTPS request apart.
const overHttps = (app) =>
    http.createServer((req, res) => {
        req.socket.encrypted = true;
        app(req, res);
    });

afterEach(async () => {
    process.env.NODE_ENV = originalNodeEnv;
    // Each copy of the app opens its own session store connection
    await Promise.all(openStores.splice(0).map((store) => store.close()));
});

describe("Session cookie in production", () => {
    test("is sent without Secure over plain HTTP, so the session keeps working", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await cartRequest(app);

        assert.equal(response.status, 400);
        const cookie = sessionCookie(response);
        assert.ok(cookie, "expected a session cookie");
        assert.doesNotMatch(cookie, /; Secure/);
        assert.match(cookie, /; HttpOnly/);
        assert.match(cookie, /; SameSite=Lax/);
    });

    test("keeps one session across plain HTTP requests", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const agent = request.agent(app);

        assert.ok(sessionCookie(await agent.patch("/api/cart/items/x").send({ quantity: 1 })));
        // The cookie was sent back and its session found, so no new one is issued
        assert.equal(sessionCookie(await agent.patch("/api/cart/items/x").send({ quantity: 1 })), undefined);
    });

    test("is marked Secure when the request came over HTTPS", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await cartRequest(overHttps(app));

        assert.match(sessionCookie(response), /; Secure/);
    });

    test("ignores X-Forwarded-Proto, since no proxy in front of the backend is trusted", async () => {
        const app = await loadApp({ NODE_ENV: "production" });
        const response = await cartRequest(app).set("X-Forwarded-Proto", "https");

        assert.doesNotMatch(sessionCookie(response), /; Secure/);
    });
});

describe("Where sessions are created", () => {
    // Only the cart reads the session, so other requests must not create one
    test("only cart requests get a session cookie", async () => {
        const app = await loadApp({ NODE_ENV: "test" });

        assert.ok(sessionCookie(await cartRequest(app)), "expected a session cookie on a cart request");

        const others = [
            request(app).get("/"),
            request(app).post("/api/users/login").send({}),
            request(app).post("/api/users/register").send({}),
            request(app).post("/api/food/recommend").send({}),
            request(app).get("/api/no-such-route"),
        ];
        for (const response of await Promise.all(others)) {
            assert.equal(sessionCookie(response), undefined, `${response.req.method} ${response.req.path}`);
        }
    });
});
