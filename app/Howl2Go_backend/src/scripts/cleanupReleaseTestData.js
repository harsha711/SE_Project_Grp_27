// Deletes the release test user's carts and sessions older than 5 minutes (scripts/release/cleanup-test-data.sh).
// Usage: RELEASE_TEST_EMAIL=<email> node src/scripts/cleanupReleaseTestData.js   (MONGODB_URI from the environment,
// like the backend; the Job gets RELEASE_TEST_EMAIL from the k6-test-user Secret)
import mongoose from "mongoose";
import connectDB from "../config/database.js";
import { cleanupReleaseTestData } from "../services/releaseTestCleanup.service.js";

const MIN_AGE_MS = 5 * 60 * 1000;
const email = process.env.RELEASE_TEST_EMAIL;

if (!email || email.trim() === "") {
    console.error("Release test cleanup needs RELEASE_TEST_EMAIL, the email the release checks log in as");
    process.exit(1);
}

try {
    await connectDB();
    const { carts, sessions } = await cleanupReleaseTestData({ email, minAgeMs: MIN_AGE_MS });
    console.log(`Deleted ${carts} release test carts and ${sessions} sessions`);
    await mongoose.disconnect();
    process.exit(0);
} catch (error) {
    console.error("Release test cleanup failed:", error);
    process.exit(1);
}
