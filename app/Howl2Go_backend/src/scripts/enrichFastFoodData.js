import mongoose from "mongoose";
import connectDB from "../config/database.js";
import FastFoodItem from "../models/FastFoodItem.js";
import { classifyItem } from "../utils/foodClassifier.js";

/**
 * Add category and tags to existing fast food items in place, keeping their
 * _ids so saved carts still point at the same items. Safe to re-run.
 */
const enrichData = async () => {
    try {
        await connectDB();

        const items = await FastFoodItem.find({}, { item: 1, company: 1 }).lean();
        const operations = items.map(({ _id, item, company }) => ({
            updateOne: {
                filter: { _id },
                update: { $set: classifyItem(item, company) },
            },
        }));

        // bulkWrite rejects an empty list, so an empty menu is a no-op rather than an error.
        const result = operations.length > 0 ? await FastFoodItem.bulkWrite(operations) : { modifiedCount: 0 };
        console.log(`✅ Classified ${result.modifiedCount} of ${items.length} items`);

        const counts = await FastFoodItem.aggregate([
            { $group: { _id: "$category", count: { $sum: 1 } } },
            { $sort: { count: -1 } },
        ]);
        counts.forEach(({ _id, count }) => console.log(`  - ${_id}: ${count}`));

        await mongoose.disconnect();
        process.exit(0);
    } catch (error) {
        console.error("Error:", error);
        process.exit(1);
    }
};

enrichData();
