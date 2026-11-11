import { test, beforeAll, afterAll } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";
import mongoose from "mongoose";
import app, { sessionStore } from "../app.js";
import connectDB from "../config/database.js";
import config from "../config/env.js";

const getMetrics = async () => (await request(app).get("/metrics").expect(200)).text;

beforeAll(async () => {
    await connectDB();
});

afterAll(async () => {
    await mongoose.connection.close();
    await sessionStore.close();
});

test("GET /metrics returns Prometheus text format", async () => {
    const response = await request(app).get("/metrics").expect(200);

    assert.match(response.headers["content-type"], /^text\/plain/);
    assert.match(response.text, /process_cpu_seconds_total/);
});

test("GET /metrics reports the app version", async () => {
    const response = await request(app).get("/metrics").expect(200);

    assert.ok(response.text.includes(`app_info{version="${config.appVersion}"} 1`));
});

test("GET /metrics does not create a session", async () => {
    const response = await request(app).get("/metrics").expect(200);

    assert.equal(response.headers["set-cookie"], undefined);
});

test("different ids on the same route share one label", async () => {
    await request(app).patch("/api/cart/items/aaaaaaaaaaaaaaaaaaaaaaaa").send({ quantity: 1 });
    await request(app).patch("/api/cart/items/bbbbbbbbbbbbbbbbbbbbbbbb").send({ quantity: 1 });

    const metrics = await getMetrics();

    assert.match(
        metrics,
        /http_server_request_duration_seconds_count\{method="PATCH",route="\/api\/cart\/items\/:foodItemId",status_code="\d+"\} 2/
    );
    assert.ok(!metrics.includes("aaaaaaaaaaaaaaaaaaaaaaaa"));
    assert.ok(!metrics.includes("bbbbbbbbbbbbbbbbbbbbbbbb"));
});

test("route labels have no trailing slash", async () => {
    await request(app).get("/api/cart").expect(200);

    const metrics = await getMetrics();

    assert.ok(metrics.includes('method="GET",route="/api/cart",status_code="200"'));
    assert.ok(!metrics.includes('route="/api/cart/"'));
});

test("unknown paths are recorded as unmatched", async () => {
    await request(app).get("/no-such-path").expect(404);

    const metrics = await getMetrics();

    assert.ok(metrics.includes('method="GET",route="unmatched",status_code="404"'));
    assert.ok(!metrics.includes("no-such-path"));
});

test("buckets include the 300 ms SLO threshold", async () => {
    await request(app).get("/api/cart").expect(200);

    const metrics = await getMetrics();

    assert.match(metrics, /http_server_request_duration_seconds_bucket\{le="0\.3",/);
});

test("health checks and scrapes are not recorded", async () => {
    await request(app).get("/api/health").expect(200);
    await request(app).get("/api/health/live").expect(200);
    await request(app).get("/api/health/ready").expect(200);
    await request(app).get("/api/cart").expect(200);

    const metrics = await getMetrics();

    assert.ok(metrics.includes('route="/api/cart"'));
    assert.ok(!metrics.includes('route="/api/health'));
    assert.ok(!metrics.includes('route="/metrics"'));
});
