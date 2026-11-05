import { test } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";
import app from "../app.js";
import config from "../config/env.js";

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
