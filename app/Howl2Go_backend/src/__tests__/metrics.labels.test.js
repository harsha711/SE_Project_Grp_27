import { test } from "@jest/globals";
import assert from "node:assert/strict";
import express from "express";
import request from "supertest";
import { register } from "../config/metrics.js";
import { recordRequestDuration } from "../middleware/metrics.middleware.js";

// A small app with the real metrics middleware and the same 404 and error handlers as app.js. No route in the real
// app passes a request on with next() or leaves an error uncaught today, so these cases need routes of their own.
const labelApp = express();
labelApp.use(recordRequestDuration);
const router = express.Router();
router.get("/answers/:id", (req, res) => res.json({ ok: true }));
router.get("/own-404/:id", (req, res) => res.status(404).json({ message: "No such item" }));
router.get("/passes-on/:id", (req, res, next) => next());
router.get("/throws/:id", async () => {
    throw new Error("broken");
});
labelApp.use("/api/labels", router);
labelApp.use((req, res) => {
    res.locals.unmatched = true;
    res.status(404).json({ message: "Resource not found" });
});
labelApp.use((err, req, res, next) => {
    res.status(500).json({ message: err.message });
});

// The request count recorded under one method, route and status
const count = async (route, status) => {
    const line = (await register.metrics())
        .split("\n")
        .find((l) => l.startsWith(`http_server_request_duration_seconds_count{method="GET",route="${route}",status_code="${status}"}`));
    return line ? Number(line.split(" ").pop()) : 0;
};

test("a route that answers is labelled with its full path", async () => {
    const before = await count("/api/labels/answers/:id", "200");
    await request(labelApp).get("/api/labels/answers/1").expect(200);
    assert.equal(await count("/api/labels/answers/:id", "200"), before + 1);
});

test("a route that answers 404 itself keeps its own label", async () => {
    const before = await count("/api/labels/own-404/:id", "404");
    await request(labelApp).get("/api/labels/own-404/1").expect(404);
    assert.equal(await count("/api/labels/own-404/:id", "404"), before + 1);
});

test("a request a route passes on to the 404 handler is unmatched", async () => {
    const before = await count("unmatched", "404");
    await request(labelApp).get("/api/labels/passes-on/1").expect(404);
    assert.equal(await count("unmatched", "404"), before + 1);
    assert.equal(await count("/passes-on/:id", "404"), 0);
    assert.equal(await count("/api/labels/passes-on/:id", "404"), 0);
});

test("an error from a route keeps the route's full path, so the SLI rules still see it", async () => {
    const before = await count("/api/labels/throws/:id", "500");
    await request(labelApp).get("/api/labels/throws/1").expect(500);
    assert.equal(await count("/api/labels/throws/:id", "500"), before + 1);
    assert.equal(await count("/throws/:id", "500"), 0);
});

test("a path no route matches is unmatched", async () => {
    const before = await count("unmatched", "404");
    await request(labelApp).get("/nowhere").expect(404);
    assert.equal(await count("unmatched", "404"), before + 1);
});
