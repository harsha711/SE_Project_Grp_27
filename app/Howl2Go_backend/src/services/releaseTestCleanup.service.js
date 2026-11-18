import mongoose from "mongoose";
import Cart from "../models/Cart.js";
import User from "../models/User.js";

// The user the release checks log in as (scripts/release/synthetic-traffic.sh)
export const RELEASE_TEST_EMAIL = "k6-release@example.com";

/**
 * Deletes the release test user's carts that haven't changed for minAgeMs, and the session each of
 * them belongs to. Newer carts are kept, since a release that has just started may be using them.
 * Returns how many carts and sessions were deleted.
 */
export const cleanupReleaseTestData = async ({ email = RELEASE_TEST_EMAIL, minAgeMs, now = new Date() }) => {
    const deleted = { carts: 0, sessions: 0 };
    const user = await User.findOne({ email }, "_id").lean();
    if (!user) return deleted;

    const cutoff = new Date(now.getTime() - minAgeMs);
    // connect-mongo keeps each session under its ID, which is the cart's sessionId
    const sessions = mongoose.connection.collection("sessions");
    const carts = await Cart.find({ userId: user._id, updatedAt: { $lt: cutoff } }, "_id").lean();
    for (const { _id } of carts) {
        // Checked again as it's deleted, so a cart a new release touched since the find is kept
        const cart = await Cart.findOneAndDelete({ _id, updatedAt: { $lt: cutoff } }).lean();
        if (!cart) continue;
        deleted.carts += 1;
        deleted.sessions += (await sessions.deleteOne({ _id: cart.sessionId })).deletedCount;
    }
    return deleted;
};
