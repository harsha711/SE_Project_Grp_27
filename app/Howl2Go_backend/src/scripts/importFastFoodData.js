import path from "path";
import { fileURLToPath } from "url";
import mongoose from "mongoose";
import connectDB from "../config/database.js";
import { parseMenuCsv, syncMenu } from "../services/menuImport.service.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const csvPath = path.join(__dirname, "../../../data/fast-food/FastFoodNutritionMenuV3.csv");

// Brings the menu in line with the CSV. Safe to re-run: items keep their _ids, so saved carts stay valid.
try {
    const items = await parseMenuCsv(csvPath);
    await connectDB();
    const { total, inserted, updated, deleted } = await syncMenu(items, {
        allowDeletes: process.env.MENU_IMPORT_ALLOW_DELETES === "true",
    });
    console.log(`Menu: ${total} items, ${inserted} inserted, ${updated} updated, ${deleted} deleted`);
    await mongoose.disconnect();
    process.exit(0);
} catch (error) {
    console.error("Menu import failed:", error);
    process.exit(1);
}
