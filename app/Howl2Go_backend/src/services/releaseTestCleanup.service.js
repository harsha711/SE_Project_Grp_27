import mongoose from "mongoose";
import Cart from "../models/Cart.js";
import User from "../models/User.js";

/**
 * Deletes the release test user's carts that haven't changed for minAgeMs, and the session each of
 * them belongs to. Newer carts are kept, since a release that has just started may be using them.
 * The email is the one the release checks log in as, from the k6-test-user Secret that
 * scripts/release/synthetic-traffic.sh creates, so it's kept in one place.
 * Returns how many carts and sessions were deleted.
 */
export const cleanupReleaseTestData = async ({ email, minAgeMs, now = new Date() }) => {
    if (typeof email !== "string" || email.trim() === "") {
        throw new Error("the release test user's email is required");
    }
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
