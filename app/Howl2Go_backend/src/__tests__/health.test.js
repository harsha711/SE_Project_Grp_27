// import test from 'node:test';
import { test, afterAll } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";
import mongoose from "mongoose";
import app, { sessionStore } from "../app.js";
import connectDB from "../config/database.js";
import config from "../config/env.js";

// Importing the app opens a session store connection
afterAll(async () => {
    await sessionStore.close();
});

test("GET /api/health responds with service status", async () => {
    const response = await request(app).get("/api/health").expect(200);

    assert.equal(response.body.status, "ok");
    assert.equal(response.body.service, "food-delivery-backend");
    assert.match(response.body.timestamp, /^\d{4}-\d{2}-\d{2}T/);
    assert.ok(response.body.uptime >= 0);
});

test("GET /api/health reports the app version", async () => {
    const originalVersion = config.appVersion;
    assert.equal(originalVersion, process.env.APP_VERSION || "dev");

    config.appVersion = "1.2.3-test";
    try {
        const response = await request(app).get("/api/health").expect(200);
        assert.equal(response.body.version, "1.2.3-test");
    } finally {
        config.appVersion = originalVersion;
    }
});

test("GET /api/health does not create a session", async () => {
    const response = await request(app).get("/api/health").expect(200);

    assert.equal(response.headers["set-cookie"], undefined);
});

test("GET /api/health/live returns ok", async () => {
    const response = await request(app).get("/api/health/live").expect(200);

    assert.equal(response.body.status, "ok");
});

test("GET /api/health/ready returns 503 when Mongo is not connected", async () => {
    const response = await request(app).get("/api/health/ready").expect(503);

    assert.equal(response.body.status, "not_ready");
});

test("GET /api/health/ready returns 200 when Mongo is connected", async () => {
    await connectDB();
    try {
        const response = await request(app).get("/api/health/ready").expect(200);
        assert.equal(response.body.status, "ready");
    } finally {
        await mongoose.connection.close();
    }
});

// Mongoose is connected; only the session store's own client is replaced
const readinessWithStore = async (fakeStore) => {
    const realStore = app.locals.sessionStore;
    await connectDB();
    app.locals.sessionStore = fakeStore;
    try {
        return await request(app).get("/api/health/ready");
    } finally {
        app.locals.sessionStore = realStore;
        await mongoose.connection.close();
    }
};

test("GET /api/health/ready returns 503 when the session store can't connect", async () => {
    const clientP = Promise.reject(new Error("connect ECONNREFUSED"));
    clientP.catch(() => {});
    const response = await readinessWithStore({ clientP });

    assert.equal(response.status, 503);
    assert.deepEqual(response.body, { status: "not_ready", reason: "session_store_unavailable" });
});

test("GET /api/health/ready returns 503 within a second when the session store doesn't answer", async () => {
    const hungClient = { db: () => ({ admin: () => ({ ping: () => new Promise(() => {}) }) }) };
    const started = Date.now();
    const response = await readinessWithStore({ clientP: Promise.resolve(hungClient) });

    assert.equal(response.status, 503);
    assert.equal(response.body.reason, "session_store_unavailable");
    assert.ok(Date.now() - started < 1000, "readiness must answer inside the probe's 1 s timeout");
});

test("GET /api/unknown returns 404 payload", async () => {
    const response = await request(app).get("/api/unknown").expect(404);

    assert.equal(response.body.message, "Resource not found");
});
