import { describe, test, beforeEach, afterEach, jest } from "@jest/globals";
import assert from "node:assert/strict";
import http from "node:http";
import express from "express";
import request from "supertest";
import { createFaultInjection } from "../middleware/fault.middleware.js";
import { recordRequestDuration } from "../middleware/metrics.middleware.js";
import { register } from "../config/metrics.js";

// Most cases turn a fault on, which logs a warning
beforeEach(() => {
    jest.spyOn(console, "warn").mockImplementation(() => {});
});

afterEach(() => {
    jest.restoreAllMocks();
});

// A small app wired like app.js: metrics first, then the faults, then the routes.
// The route answers with the given status (200 by default).
const buildApp = (fault, route, status = 200) => {
    const app = express();
    const calls = { count: 0 };
    app.use(recordRequestDuration);
    app.use("/api", fault);
    app.get(route, (req, res) => {
        calls.count += 1;
        res.status(status).json({ ok: status < 400 });
    });
    return { app, calls };
};

const countFor = async (route, status) => {
    const metrics = await register.metrics();
    const line = metrics
        .split("\n")
        .find((l) => l.startsWith(`http_server_request_duration_seconds_count{method="GET",route="${route}",status_code="${status}"}`));
    return line ? Number(line.split(" ").pop()) : 0;
};

// Returns the given values in turn, so a share of requests can be picked exactly
const sequence = (...values) => {
    let i = 0;
    return () => values[i++ % values.length];
};

describe("createFaultInjection settings", () => {
    test("is off when nothing is set", () => {
        assert.equal(createFaultInjection({}), null);
        assert.equal(createFaultInjection({ errorRate: "", latencyMs: "", delayStartS: "" }), null);
        assert.equal(createFaultInjection({ errorRate: "0", latencyMs: "0" }), null);
    });

    test("is off when only the start delay is set", () => {
        assert.equal(createFaultInjection({ delayStartS: "30" }), null);
    });

    test("accepts the edge values", () => {
        assert.equal(typeof createFaultInjection({ errorRate: "1" }), "function");
        assert.equal(typeof createFaultInjection({ errorRate: " 0.5 ", latencyMs: "60000", delayStartS: "0" }), "function");
    });

    test.each([
        ["errorRate", "1.5", /FAULT_ERROR_RATE/],
        ["errorRate", "-0.1", /FAULT_ERROR_RATE/],
        ["errorRate", "abc", /FAULT_ERROR_RATE/],
        ["errorRate", " ", /FAULT_ERROR_RATE/],
        ["errorRate", "Infinity", /FAULT_ERROR_RATE/],
        ["errorRate", "NaN", /FAULT_ERROR_RATE/],
        ["errorRate", "0x1", /FAULT_ERROR_RATE/],
        ["errorRate", "+0.5", /FAULT_ERROR_RATE/],
        ["latencyMs", "-5", /FAULT_LATENCY_MS/],
        ["latencyMs", "1.5", /FAULT_LATENCY_MS/],
        ["latencyMs", "slow", /FAULT_LATENCY_MS/],
        ["latencyMs", "60001", /FAULT_LATENCY_MS/],
        ["latencyMs", "1e3", /FAULT_LATENCY_MS/],
        ["delayStartS", "-1", /FAULT_DELAY_START_S/],
        ["delayStartS", "2.5", /FAULT_DELAY_START_S/],
    ])("refuses %s=%j", (name, value, message) => {
        assert.throws(() => createFaultInjection({ errorRate: "0.1", [name]: value }), message);
    });

    test("warns when it is on", () => {
        createFaultInjection({ errorRate: "0.07", latencyMs: "100" });
        assert.equal(console.warn.mock.calls.length, 1);
        assert.match(console.warn.mock.calls[0][0], /fault injection is on.*error rate 0\.07, 100 ms/i);
    });
});

describe("injected errors", () => {
    test("answer 500 and are recorded under the route that was hit", async () => {
        const { app } = buildApp(createFaultInjection({ errorRate: "1" }), "/api/fault-test/:id");

        const response = await request(app).get("/api/fault-test/123");

        assert.equal(response.status, 500);
        assert.deepEqual(response.body, { success: false, message: "Injected fault" });
        assert.equal(await countFor("/api/fault-test/:id", "500"), 1);
        assert.equal(await countFor("unmatched", "500"), 0);
    });

    test("also turn other successful answers, like 201, into 500", async () => {
        const { app } = buildApp(createFaultInjection({ errorRate: "1" }), "/api/fault-created/:id", 201);

        assert.equal((await request(app).get("/api/fault-created/1")).status, 500);
    });

    test.each([400, 401, 404])("leave a %i from the route as it is", async (status) => {
        const { app } = buildApp(createFaultInjection({ errorRate: "1" }), `/api/fault-client-${status}/:id`, status);

        const response = await request(app).get(`/api/fault-client-${status}/1`);

        assert.equal(response.status, status);
        assert.deepEqual(response.body, { ok: false });
    });

    test("leave a 404 for an unknown URL as it is", async () => {
        const { app } = buildApp(createFaultInjection({ errorRate: "1" }), "/api/fault-known/:id");
        app.use((req, res) => res.status(404).json({ message: "Resource not found" }));

        assert.equal((await request(app).get("/api/no-such-route")).status, 404);
    });

    test("still run the route's handler, like a release that fails after doing the work", async () => {
        const { app, calls } = buildApp(createFaultInjection({ errorRate: "1" }), "/api/fault-side/:id");

        await request(app).get("/api/fault-side/1");

        assert.equal(calls.count, 1);
    });

    test("hit the configured share of requests", async () => {
        // One value in five is under 0.2, so exactly one request in five fails
        const fault = createFaultInjection({ errorRate: "0.2" }, { random: sequence(0.1, 0.3, 0.5, 0.7, 0.9) });
        const { app } = buildApp(fault, "/api/fault-share/:id");

        const statuses = [];
        for (let i = 0; i < 20; i++) {
            statuses.push((await request(app).get(`/api/fault-share/${i}`)).status);
        }

        assert.equal(statuses.filter((s) => s === 500).length, 4);
        assert.equal(statuses.filter((s) => s === 200).length, 16);
    });

    test("only start after the start delay", async () => {
        let clock = 1_000_000;
        const fault = createFaultInjection({ errorRate: "1", delayStartS: "30" }, { now: () => clock });
        const { app } = buildApp(fault, "/api/fault-delay/:id");

        clock += 29_000;
        assert.equal((await request(app).get("/api/fault-delay/1")).status, 200);
        clock += 1_000;
        assert.equal((await request(app).get("/api/fault-delay/2")).status, 500);
    });
});

describe("injected latency", () => {
    test("delays the response and is counted in the route's duration", async () => {
        const { app } = buildApp(createFaultInjection({ latencyMs: "300" }), "/api/fault-slow/:id");

        const started = Date.now();
        const response = await request(app).get("/api/fault-slow/1");

        assert.equal(response.status, 200);
        assert.ok(Date.now() - started >= 290, "expected about 300 ms of delay");
        const metrics = await register.metrics();
        // 300 ms lands above the 0.25 s bucket, so that bucket doesn't count the request
        assert.match(metrics, /http_server_request_duration_seconds_bucket\{le="0.25",method="GET",route="\/api\/fault-slow\/:id",status_code="200"\} 0/);
    });

    test("doesn't run the request if the client gives up during the delay", async () => {
        const { app, calls } = buildApp(createFaultInjection({ latencyMs: "500" }), "/api/fault-abort/:id");
        const server = app.listen(0);
        const { port } = server.address();

        await new Promise((resolve) => {
            const req = http.get({ port, path: "/api/fault-abort/1" });
            req.on("error", () => resolve());
            setTimeout(() => req.destroy(), 100);
        });
        // Past the 500 ms the request would have waited
        await new Promise((resolve) => setTimeout(resolve, 600));
        await new Promise((resolve) => server.close(resolve));

        assert.equal(calls.count, 0);
    });
});

describe("the real app", () => {
    // app.js reads its settings on import, so each case loads a fresh copy
    const faultVars = ["FAULT_ERROR_RATE", "FAULT_LATENCY_MS", "FAULT_DELAY_START_S"];
    const original = Object.fromEntries(faultVars.map((name) => [name, process.env[name]]));
    const openStores = [];
    const loadApp = async (env) => {
        faultVars.forEach((name) => delete process.env[name]);
        Object.assign(process.env, env);
        let app;
        await jest.isolateModulesAsync(async () => {
            const loaded = await import("../app.js");
            app = loaded.default;
            openStores.push(loaded.sessionStore);
        });
        return app;
    };

    afterEach(async () => {
        faultVars.forEach((name) => {
            if (original[name] === undefined) delete process.env[name];
            else process.env[name] = original[name];
        });
        // These cases never touch the session store, so wait for its startup index (connect-mongo 5's
        // collectionP) before closing it, or the index creation fails on a closed client
        await Promise.all(
            openStores.splice(0).map(async (store) => {
                await store.collectionP?.catch(() => {});
                await store.close();
            })
        );
    });

    const timed = async (req) => {
        const started = Date.now();
        const response = await req;
        return { status: response.status, ms: Date.now() - started };
    };

    test("is unchanged when no fault is set", async () => {
        const app = await loadApp({});

        // Without a token the profile route answers 401
        assert.equal((await request(app).get("/api/users/profile")).status, 401);
        assert.equal(console.warn.mock.calls.length, 0);
    });

    test("delays API requests but never health checks or /metrics", async () => {
        const app = await loadApp({ FAULT_LATENCY_MS: "400" });

        const api = await timed(request(app).get("/api/users/profile"));
        const live = await timed(request(app).get("/api/health/live"));
        const metrics = await timed(request(app).get("/metrics"));

        assert.equal(api.status, 401);
        assert.ok(api.ms >= 390, `API request took ${api.ms} ms, expected the 400 ms delay`);
        assert.equal(live.status, 200);
        assert.ok(live.ms < 390, `health check took ${live.ms} ms, so it was delayed`);
        assert.equal(metrics.status, 200);
        assert.ok(metrics.ms < 390, `/metrics took ${metrics.ms} ms, so it was delayed`);
    });

    test("leaves a client's own mistake as it is when errors are on", async () => {
        const app = await loadApp({ FAULT_ERROR_RATE: "1" });

        assert.equal((await request(app).get("/api/users/profile")).status, 401);
        assert.equal((await request(app).get("/api/health/live")).status, 200);
    });

    test("refuses to start with an invalid setting", async () => {
        await assert.rejects(loadApp({ FAULT_ERROR_RATE: "lots" }), /FAULT_ERROR_RATE/);
    });
});
