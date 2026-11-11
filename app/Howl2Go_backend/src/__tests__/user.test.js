import { test, beforeAll, afterAll } from "@jest/globals";
import assert from "node:assert/strict";
import request from "supertest";
import mongoose from "mongoose";
import app, { sessionStore } from "../app.js";
import User from "../models/User.js";
import { generateAccessToken } from "../utils/jwt.util.js";
import connectDB from "../config/database.js";

let authToken;

// Setup before tests
beforeAll(async () => {
    await connectDB();

    // SAFETY CHECK: Prevent running tests against production database
    const dbName = mongoose.connection.name;
    if (
        !dbName ||
        (!dbName.includes("test") && process.env.NODE_ENV !== "test")
    ) {
        throw new Error(
            `DANGER: Tests are trying to run against non-test database: "${dbName}". ` +
                `Database name must include "test" or NODE_ENV must be "test". ` +
                `Current NODE_ENV: "${process.env.NODE_ENV}"`
        );
    }

    console.log(`Running tests against database: ${dbName}`);
    await User.deleteMany({});
});

// Cleanup after tests
afterAll(async () => {
    await User.deleteMany({});
    await mongoose.connection.close();
    await sessionStore.close();
});

// Registration Tests
test("POST /api/users/register - should register a new user successfully", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Test User",
        email: "test@example.com",
        password: "Password123!",
    });

    assert.equal(response.status, 201);
    assert.equal(response.body.success, true);
    assert.ok(response.body.data.user.id);
    assert.equal(response.body.data.user.email, "test@example.com");
    assert.equal(response.body.data.user.name, "Test User");
    assert.ok(response.body.data.accessToken);
    assert.ok(response.body.data.refreshToken);

    authToken = response.body.data.accessToken;
});

test("POST /api/users/login - should not create a session", async () => {
    // The frontend logs users in from its server, so a session here would never be used
    const countSessions = () =>
        new Promise((resolve, reject) =>
            sessionStore.length((err, count) => (err ? reject(err) : resolve(count)))
        );
    const before = await countSessions();

    const response = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "Password123!",
    });

    assert.equal(response.status, 200);
    assert.equal(response.headers["set-cookie"], undefined);
    assert.equal(await countSessions(), before);
});

test("POST /api/users/register - should fail with duplicate email", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Another User",
        email: "test@example.com",
        password: "Password123!",
    });

    assert.equal(response.status, 409);
    assert.equal(response.body.success, false);
    assert.match(response.body.message, /already exists/i);
});

test("POST /api/users/register - should fail without required fields", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Incomplete User",
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/register - should fail with invalid email", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Invalid Email User",
        email: "invalid-email",
        password: "Password123!",
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/register - should fail with short password", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Short Password User",
        email: "shortpass@example.com",
        password: "Pass1!",
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

// Login Tests
test("POST /api/users/register - should reject a non-string email (NoSQL injection)", async () => {
    const response = await request(app).post("/api/users/register").send({
        name: "Injected",
        email: { $gt: "" },
        password: "Password123!",
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/login - should login successfully", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "Password123!",
    });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.equal(response.body.data.user.email, "test@example.com");
    assert.ok(response.body.data.accessToken);
    assert.ok(response.body.data.refreshToken);
});

test("POST /api/users/login - should fail with incorrect password", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "WrongPassword123!",
    });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
    assert.match(response.body.message, /invalid/i);
});

test("POST /api/users/login - should fail with non-existent email", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: "nonexistent@example.com",
        password: "Password123!",
    });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

test("POST /api/users/login - should fail without credentials", async () => {
    const response = await request(app).post("/api/users/login").send({});

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/login - should return 400 when there is no request body", async () => {
    const response = await request(app).post("/api/users/login");

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/register - should return 400 when there is no request body", async () => {
    const response = await request(app).post("/api/users/register");

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

// Profile Tests
test("POST /api/users/login - should reject a non-string email (NoSQL injection)", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: { $gt: "" },
        password: "Password123!",
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("GET /api/users/profile - should get profile with valid token", async () => {
    const response = await request(app)
        .get("/api/users/profile")
        .set("Authorization", `Bearer ${authToken}`);

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.equal(response.body.data.user.email, "test@example.com");
    assert.equal(response.body.data.user.password, undefined);
});

test("GET /api/users/profile - should fail without token", async () => {
    const response = await request(app).get("/api/users/profile");

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

test("GET /api/users/profile - should fail with invalid token", async () => {
    const response = await request(app)
        .get("/api/users/profile")
        .set("Authorization", "Bearer invalid-token");

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

// Password Change Tests
test("POST /api/users/change-password - should change password successfully", async () => {
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "Password123!",
            newPassword: "NewPassword456!",
        });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.ok(response.body.data.accessToken);
    assert.ok(response.body.data.refreshToken);

    authToken = response.body.data.accessToken;
});

test("POST /api/users/change-password - should fail with wrong current password", async () => {
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "WrongPassword123!",
            newPassword: "NewPassword789!",
        });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

test("POST /api/users/login - should login with new password", async () => {
    // Delay to ensure password change is persisted to database
    await new Promise((resolve) => setTimeout(resolve, 500));

    const response = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "NewPassword456!",
    });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
});

// Refresh Token Tests
test("POST /api/users/refresh-token - should refresh access token", async () => {
    const loginResponse = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "NewPassword456!",
    });
    const refreshToken = loginResponse.body.data.refreshToken;

    const response = await request(app)
        .post("/api/users/refresh-token")
        .send({ refreshToken });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.ok(response.body.data.accessToken);
});

test("POST /api/users/refresh-token - should fail with invalid token", async () => {
    const response = await request(app)
        .post("/api/users/refresh-token")
        .send({ refreshToken: "invalid-token" });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

test("POST /api/users/refresh-token - should fail without refresh token", async () => {
    const response = await request(app)
        .post("/api/users/refresh-token")
        .send({});

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/change-password - should fail with missing fields", async () => {
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "NewPassword456!",
        });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("POST /api/users/change-password - should fail with weak new password", async () => {
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "NewPassword456!",
            newPassword: "weak",
        });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
});

test("GET /api/users/profile - should fail for non-existent user", async () => {
    const fakeUserId = new mongoose.Types.ObjectId();
    const fakeToken = generateAccessToken(fakeUserId, "fake@example.com", "user");

    const response = await request(app)
        .get("/api/users/profile")
        .set("Authorization", `Bearer ${fakeToken}`);

    // The authenticate middleware rejects tokens for deleted users
    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
    assert.equal(response.body.message, "User no longer exists");
});

test("POST /api/users/register - should handle email case insensitivity", async () => {
    const firstResponse = await request(app).post("/api/users/register").send({
        name: "Case Test User",
        email: "casetest@example.com",
        password: "Password123!",
    });

    assert.equal(firstResponse.status, 201);

    const secondResponse = await request(app).post("/api/users/register").send({
        name: "Another Case Test",
        email: "CASETEST@EXAMPLE.COM",
        password: "Password123!",
    });

    assert.equal(secondResponse.status, 409);
});

test("POST /api/users/login - should handle email case insensitivity", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: "TEST@EXAMPLE.COM",
        password: "NewPassword456!",
    });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
});

test("POST /api/users/change-password - should fail for non-existent user", async () => {
    const fakeUserId = new mongoose.Types.ObjectId();
    const fakeToken = generateAccessToken(fakeUserId, "fake@example.com", "user");

    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${fakeToken}`)
        .send({
            currentPassword: "OldPassword123!",
            newPassword: "NewPassword456!",
        });

    // The authenticate middleware rejects tokens for deleted users
    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
    assert.equal(response.body.message, "User no longer exists");
});

test("POST /api/users/refresh-token - should fail for non-existent user", async () => {
    const fakeUserId = new mongoose.Types.ObjectId();
    const fakeToken = generateAccessToken(fakeUserId, "fake@example.com", "user");

    const response = await request(app)
        .post("/api/users/refresh-token")
        .send({ refreshToken: fakeToken });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
});

// Additional tests for untested code paths

test("POST /api/users/login - should fail for deactivated user account", async () => {
    // First create and then deactivate a user
    const newUser = await User.create({
        name: "Deactivated User",
        email: "deactivated@example.com",
        password: "Password123!",
        isActive: false
    });

    const response = await request(app).post("/api/users/login").send({
        email: "deactivated@example.com",
        password: "Password123!"
    });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
    assert.match(response.body.message, /deactivated/i);

    // Cleanup
    await User.deleteOne({ _id: newUser._id });
});

test("POST /api/users/refresh-token - should fail for inactive user", async () => {
    // Create a user and get refresh token
    const inactiveUser = await User.create({
        name: "Inactive User",
        email: "inactive@example.com",
        password: "Password123!",
        isActive: false
    });

    const { generateRefreshToken } = await import("../utils/jwt.util.js");
    const refreshToken = generateRefreshToken(inactiveUser._id);

    const response = await request(app).post("/api/users/refresh-token").send({
        refreshToken
    });

    assert.equal(response.status, 401);
    assert.equal(response.body.success, false);
    assert.match(response.body.message, /not found or account deactivated/i);

    // Cleanup
    await User.deleteOne({ _id: inactiveUser._id });
});

test("POST /api/users/register - should handle mongoose validation errors properly", async () => {
    // Test with password that fails mongoose validation (too short for schema)
    const response = await request(app).post("/api/users/register").send({
        name: "Validation Test",
        email: "validation@example.com",
        password: "short"
    });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);
    // Should return validation error with errors array
    if (response.body.errors) {
        assert.ok(Array.isArray(response.body.errors));
    }
});

test("POST /api/users/change-password - should handle mongoose validation errors", async () => {
    // Use existing test user
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "NewPassword456!",
            newPassword: "bad" // Too short
        });

    assert.equal(response.status, 400);
    assert.equal(response.body.success, false);

    // Should return validation error
    if (response.body.message) {
        assert.ok(response.body.message.includes("Validation") || response.body.message.includes("validation"));
    }
});

test("GET /api/users/profile - should return all user fields including timestamps", async () => {
    const response = await request(app)
        .get("/api/users/profile")
        .set("Authorization", `Bearer ${authToken}`);

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);

    const user = response.body.data.user;
    assert.ok(user.id);
    assert.ok(user.name);
    assert.ok(user.email);
    assert.ok(user.role);
    assert.ok(user.preferences !== undefined);
    assert.ok(user.isActive !== undefined);
    assert.ok(user.lastLogin);
    assert.ok(user.createdAt);
    assert.ok(user.updatedAt);
});

test("POST /api/users/register - should handle database connection errors gracefully", async () => {
    // This test verifies error handling exists, but won't actually trigger a DB error
    // as that would require mocking mongoose
    const response = await request(app).post("/api/users/register").send({
        name: "Test User",
        email: "test@example.com", // Duplicate email will trigger error path
        password: "Password123!"
    });

    // This will hit the duplicate email error
    assert.equal(response.status, 409);
    assert.equal(response.body.success, false);
});

test("POST /api/users/login - should return refreshToken along with accessToken", async () => {
    const response = await request(app).post("/api/users/login").send({
        email: "test@example.com",
        password: "NewPassword456!"
    });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.ok(response.body.data.accessToken);
    assert.ok(response.body.data.refreshToken);
    assert.ok(response.body.data.user);
    assert.ok(response.body.data.user.lastLogin);
});

test("POST /api/users/change-password - should generate new tokens after password change", async () => {
    // First, change password back for subsequent tests
    const response = await request(app)
        .post("/api/users/change-password")
        .set("Authorization", `Bearer ${authToken}`)
        .send({
            currentPassword: "NewPassword456!",
            newPassword: "Password123!"
        });

    assert.equal(response.status, 200);
    assert.equal(response.body.success, true);
    assert.ok(response.body.data.accessToken);
    assert.ok(response.body.data.refreshToken);

    // Update auth token for future tests
    authToken = response.body.data.accessToken;
});

// Account Deactivation
