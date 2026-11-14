import fs from "fs";
import csv from "csv-parser";
import FastFoodItem from "../models/FastFoodItem.js";
import { classifyItem } from "../utils/foodClassifier.js";

const parseNumber = (value) => {
    if (!value || value.trim() === "") {
        return null;
    }
    const parsed = parseFloat(value);
    return isNaN(parsed) ? null : parsed;
};

const toItem = (row) => ({
    company: row.Company.trim(),
    item: row.Item.trim(),
    ...classifyItem(row.Item, row.Company),
    calories: parseNumber(row["Calories"]),
    caloriesFromFat: parseNumber(row["Calories from Fat"]),
    totalFat: parseNumber(row["Total Fat (g)"]),
    saturatedFat: parseNumber(row["Saturated Fat (g)"]),
    transFat: parseNumber(row["Trans Fat (g)"]),
    cholesterol: parseNumber(row["Cholesterol (mg)"]),
    sodium: parseNumber(row["Sodium (mg)"]),
    carbs: parseNumber(row["Carbs (g)"]),
    fiber: parseNumber(row["Fiber (g)"]),
    sugars: parseNumber(row["Sugars (g)"]),
    protein: parseNumber(row["Protein (g)"]),
    weightWatchersPoints: parseNumber(row["Weight Watchers Pnts"]),
});

/**
 * Reads and validates the whole menu CSV. Nothing touches the database until this succeeds, so a missing or
 * malformed file leaves the current menu in place.
 */
export const parseMenuCsv = (csvPath) =>
    new Promise((resolve, reject) => {
        const items = [];
        fs.createReadStream(csvPath)
            .on("error", reject)
            .pipe(
                csv({
                    // Headers in the CSV contain line breaks and repeated spaces
                    mapHeaders: ({ header }) => header.replace(/\r?\n/g, " ").replace(/\s+/g, " ").trim(),
                })
            )
            .on("data", (row) => {
                // Blank and repeated header rows have no company or item
                if (row.Company?.trim() && row.Item?.trim()) {
                    items.push(toItem(row));
                }
            })
            .on("error", reject)
            .on("end", () => {
                if (items.length === 0) {
                    reject(new Error(`${csvPath} has no menu items`));
                    return;
                }
                const invalid = items
                    .map((item, index) => [index, new FastFoodItem(item).validateSync()])
                    .filter(([, error]) => error);
                if (invalid.length > 0) {
                    const [index, error] = invalid[0];
                    reject(new Error(`${invalid.length} invalid menu rows; row ${index + 1}: ${error.message}`));
                    return;
                }
                resolve(items);
            });
    });

const keyOf = ({ company, item }) => `${company}\u0000${item}`;
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/**
 * Makes the menu collection match `items` while keeping the _id of every item that stays, so saved carts keep
 * pointing at the same items. Running it again with the same items changes nothing.
 *
 * The CSV has rows that share a company and item name (for example several Burger King "16 fl oz" drinks), so
 * an item is matched by name plus its position among rows with that name: the nth row with a name updates the
 * nth existing item with that name, oldest _id first. The original import inserted rows in CSV order, so this
 * lines up with the existing data. A run that stops part way leaves items this matching picks up next time.
 */
export const syncMenu = async (items) => {
    const fields = Object.keys(items[0]);
    const existing = await FastFoodItem.find({}, fields.join(" ")).sort({ _id: 1 }).lean();
    const byKey = new Map();
    for (const doc of existing) {
        const docs = byKey.get(keyOf(doc)) ?? [];
        docs.push(doc);
        byKey.set(keyOf(doc), docs);
    }

    const operations = [];
    for (const item of items) {
        const doc = byKey.get(keyOf(item))?.shift();
        if (!doc) {
            operations.push({ insertOne: { document: item } });
        } else if (fields.some((field) => !same(doc[field], item[field]))) {
            operations.push({ updateOne: { filter: { _id: doc._id }, update: { $set: item } } });
        }
    }
    const stale = [...byKey.values()].flat().map(({ _id }) => _id);
    if (stale.length > 0) {
        operations.push({ deleteMany: { filter: { _id: { $in: stale } } } });
    }

    const result = operations.length > 0 ? await FastFoodItem.bulkWrite(operations) : null;
    return {
        total: items.length,
        inserted: result?.insertedCount ?? 0,
        updated: result?.modifiedCount ?? 0,
        deleted: result?.deletedCount ?? 0,
    };
};
