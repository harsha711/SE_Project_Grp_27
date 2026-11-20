import { describe, test, expect, beforeAll, beforeEach, afterAll } from "@jest/globals";
import mongoose from "mongoose";
import connectDB from "../config/database.js";
import Cart from "../models/Cart.js";
import User from "../models/User.js";
import { cleanupReleaseTestData } from "../services/releaseTestCleanup.service.js";

const RELEASE_TEST_EMAIL = "k6-release@example.com";
const OTHER_EMAIL = "cleanup-other-user@example.com";
const MIN_AGE_MS = 5 * 60 * 1000;
const now = new Date();
const minutesAgo = (minutes) => new Date(now.getTime() - minutes * 60 * 1000);

describe("cleanupReleaseTestData", () => {
    let sessions;
    let testUser;
    let otherUser;

    // A cart last changed at `changed`, and the session it belongs to
    const cartWithSession = async (user, sessionId, changed) => {
        await sessions.insertOne({ _id: sessionId, expires: minutesAgo(-60), session: "{}" });
        const cart = await Cart.create({ sessionId, userId: user._id, items: [] });
        await Cart.updateOne({ _id: cart._id }, { $set: { updatedAt: changed } }, { timestamps: false });
    };
    const cartIds = async () => (await Cart.find({}, "sessionId").lean()).map(({ sessionId }) => sessionId).sort();
    const sessionIds = async () => (await sessions.find({}, { projection: { _id: 1 } }).toArray()).map(({ _id }) => _id).sort();

    beforeAll(async () => {
        await connectDB();
        const dbName = mongoose.connection.name;
        if (!dbName || (!dbName.includes("test") && process.env.NODE_ENV !== "test")) {
            throw new Error(`Refusing to run against non-test database "${dbName}"`);
        }
        sessions = mongoose.connection.collection("sessions");
    });

    beforeEach(async () => {
        await Cart.deleteMany({});
        await sessions.deleteMany({});
        await User.deleteMany({ email: { $in: [RELEASE_TEST_EMAIL, OTHER_EMAIL] } });
        testUser = await User.create({ name: "Release Test", email: RELEASE_TEST_EMAIL, password: "release-test-password" });
        otherUser = await User.create({ name: "Other User", email: OTHER_EMAIL, password: "other-user-password" });
    });

    afterAll(async () => {
        await Cart.deleteMany({});
        await sessions.deleteMany({});
        await User.deleteMany({ email: { $in: [RELEASE_TEST_EMAIL, OTHER_EMAIL] } });
        await mongoose.connection.close();
    });

    test("deletes the test user's old carts and their sessions, and nothing else", async () => {
        await cartWithSession(testUser, "test-old-1", minutesAgo(60));
        await cartWithSession(testUser, "test-old-2", minutesAgo(6));
        await cartWithSession(testUser, "test-recent", minutesAgo(1));
        await cartWithSession(otherUser, "other-old", minutesAgo(60));
        await sessions.insertOne({ _id: "no-cart", expires: minutesAgo(-60), session: "{}" });

        const deleted = await cleanupReleaseTestData({ email: RELEASE_TEST_EMAIL, minAgeMs: MIN_AGE_MS, now });

        expect(deleted).toEqual({ carts: 2, sessions: 2 });
        expect(await cartIds()).toEqual(["other-old", "test-recent"]);
        expect(await sessionIds()).toEqual(["no-cart", "other-old", "test-recent"]);
        expect(await User.countDocuments({ email: { $in: [RELEASE_TEST_EMAIL, OTHER_EMAIL] } })).toBe(2);
    });

    test("a second run deletes nothing", async () => {
        await cartWithSession(testUser, "test-old", minutesAgo(60));
        await cartWithSession(testUser, "test-recent", minutesAgo(1));

        await cleanupReleaseTestData({ email: RELEASE_TEST_EMAIL, minAgeMs: MIN_AGE_MS, now });
        const second = await cleanupReleaseTestData({ email: RELEASE_TEST_EMAIL, minAgeMs: MIN_AGE_MS, now });

        expect(second).toEqual({ carts: 0, sessions: 0 });
        expect(await cartIds()).toEqual(["test-recent"]);
        expect(await sessionIds()).toEqual(["test-recent"]);
    });

    test("does nothing when the test user doesn't exist", async () => {
        await cartWithSession(otherUser, "other-old", minutesAgo(60));
        await User.deleteOne({ email: RELEASE_TEST_EMAIL });

        expect(await cleanupReleaseTestData({ email: RELEASE_TEST_EMAIL, minAgeMs: MIN_AGE_MS, now })).toEqual({ carts: 0, sessions: 0 });
        expect(await cartIds()).toEqual(["other-old"]);
        expect(await sessionIds()).toEqual(["other-old"]);
    });

    test("deletes an old cart whose session has already expired", async () => {
        await cartWithSession(testUser, "test-old", minutesAgo(60));
        await sessions.deleteOne({ _id: "test-old" });

        expect(await cleanupReleaseTestData({ email: RELEASE_TEST_EMAIL, minAgeMs: MIN_AGE_MS, now })).toEqual({ carts: 1, sessions: 0 });
        expect(await cartIds()).toEqual([]);
    });

    test.each([undefined, "", "  "])("refuses to run without the test user's email (%p) and deletes nothing", async (email) => {
        await cartWithSession(testUser, "test-old", minutesAgo(60));

        await expect(cleanupReleaseTestData({ email, minAgeMs: MIN_AGE_MS, now })).rejects.toThrow("email is required");
        expect(await cartIds()).toEqual(["test-old"]);
        expect(await sessionIds()).toEqual(["test-old"]);
    });
});
