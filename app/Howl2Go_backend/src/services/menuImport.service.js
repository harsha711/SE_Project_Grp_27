import fs from "fs";
import csv from "csv-parser";
import FastFoodItem from "../models/FastFoodItem.js";
import { classifyItem } from "../utils/foodClassifier.js";

// Column -> field. Every column must be in the file, so a renamed header fails the import instead of emptying a field.
const COLUMNS = {
    Calories: "calories",
    "Calories from Fat": "caloriesFromFat",
    "Total Fat (g)": "totalFat",
    "Saturated Fat (g)": "saturatedFat",
    "Trans Fat (g)": "transFat",
    "Cholesterol (mg)": "cholesterol",
    "Sodium (mg)": "sodium",
    "Carbs (g)": "carbs",
    "Fiber (g)": "fiber",
    "Sugars (g)": "sugars",
    "Protein (g)": "protein",
    "Weight Watchers Pnts": "weightWatchersPoints",
};
const HEADERS = ["Company", "Item", ...Object.keys(COLUMNS)];

// A blank cell has no value. "<1" and "<5" are in the source data and have always been stored as unknown.
// Anything else that isn't a plain non-negative decimal is an error, so a typo can't quietly erase a value, and
// "-300" or "0x12C" (which Number() accepts) can't become a negative or hex-read nutrient.
const parseNumber = (value, column) => {
    const text = (value ?? "").trim();
    if (text === "" || /^<\d+(\.\d+)?$/.test(text)) {
        return null;
    }
    if (!/^\d+(\.\d+)?$/.test(text)) {
        throw new Error(`${column} is "${text}", not a number`);
    }
    // Enough digits pass the pattern but overflow to Infinity, which the model's validation also accepts
    const number = Number(text);
    if (!Number.isFinite(number)) {
        throw new Error(`${column} has ${text.length} characters, too large to store`);
    }
    return number;
};

const toItem = (row) => ({
    company: row.Company.trim(),
    item: row.Item.trim(),
    ...classifyItem(row.Item, row.Company),
    ...Object.fromEntries(Object.entries(COLUMNS).map(([column, field]) => [field, parseNumber(row[column], column)])),
});

/**
 * Reads and validates the whole menu CSV. Nothing touches the database until this succeeds, so a missing or
 * malformed file leaves the current menu in place.
 */
export const parseMenuCsv = (csvPath) =>
    new Promise((resolve, reject) => {
        const items = [];
        const errors = [];
        let rowNumber = 0;
        fs.createReadStream(csvPath)
            .on("error", reject)
            .pipe(
                csv({
                    // Headers in the CSV contain line breaks and repeated spaces
                    mapHeaders: ({ header }) => header.replace(/\s+/g, " ").trim(),
                    // A row with a missing or extra cell, or an unclosed quote, would shift values into other columns
                    strict: true,
                })
            )
            .on("headers", (headers) => {
                // The parser keeps only the last of two same-named columns
                const repeated = headers.filter((header, index) => headers.indexOf(header) !== index);
                if (repeated.length > 0) {
                    errors.push(`repeated columns: ${repeated.join(", ")}`);
                }
                const missing = HEADERS.filter((header) => !headers.includes(header));
                if (missing.length > 0) {
                    errors.push(`missing columns: ${missing.join(", ")}`);
                }
            })
            .on("data", (row) => {
                rowNumber += 1;
                // Some rows name only a company and are otherwise blank
                const { Company: company = "", ...rest } = row;
                if (Object.values(rest).every((value) => !value?.trim())) {
                    return;
                }
                try {
                    if (!company.trim() || !row.Item?.trim()) {
                        throw new Error("Company and Item are both required");
                    }
                    const item = toItem(row);
                    const invalid = new FastFoodItem(item).validateSync();
                    if (invalid) {
                        throw invalid;
                    }
                    items.push(item);
                } catch (error) {
                    errors.push(`data row ${rowNumber}: ${error.message}`);
                }
            })
            .on("error", (error) => reject(new Error(`${csvPath} is invalid; data row ${rowNumber + 1}: ${error.message}`)))
            .on("end", () => {
                if (errors.length > 0) {
                    const count = errors.length === 1 ? "1 problem" : `${errors.length} problems`;
                    reject(new Error(`${csvPath} is invalid (${count}); first: ${errors[0]}`));
                } else if (items.length === 0) {
                    reject(new Error(`${csvPath} has no menu items`));
                } else {
                    resolve(items);
                }
            });
    });

const keyOf = ({ company, item }) => `${company}\u0000${item}`;
const MAX_DELETE_SHARE = 0.05;
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/**
 * Makes the menu collection match `items` while keeping the _id of every item that stays, so saved carts keep
 * pointing at the same items. Running it again with the same items changes nothing.
 *
 * The CSV has rows that share a company and item name (for example several Burger King "16 fl oz" drinks). Within
 * such a group, a row first keeps an existing item with exactly the same values, so adding, removing or reordering
 * rows leaves the others alone. Rows still unmatched then update the remaining items in order, oldest _id first,
 * which is where an edited value lands. A run that stops part way leaves items this matching picks up next time.
 *
 * It refuses to delete more than MAX_DELETE_SHARE of the menu unless `allowDeletes` is set, so a truncated or wrong
 * CSV can't wipe items that saved carts point at.
 */
export const syncMenu = async (items, { allowDeletes = false } = {}) => {
    const fields = Object.keys(items[0]);
    const differs = (doc, item) => fields.some((field) => !same(doc[field], item[field]));
    const existing = await FastFoodItem.find({}, fields.join(" ")).sort({ _id: 1 }).lean();
    const groups = new Map();
    const group = (key) => groups.get(key) ?? groups.set(key, { docs: [], items: [] }).get(key);
    existing.forEach((doc) => group(keyOf(doc)).docs.push(doc));
    items.forEach((item) => group(keyOf(item)).items.push(item));

    const operations = [];
    const stale = [];
    for (const { docs, items: rows } of groups.values()) {
        const unmatched = [];
        for (const item of rows) {
            const index = docs.findIndex((doc) => !differs(doc, item));
            if (index === -1) {
                unmatched.push(item);
            } else {
                docs.splice(index, 1);
            }
        }
        for (const item of unmatched) {
            const doc = docs.shift();
            operations.push(
                doc
                    ? { updateOne: { filter: { _id: doc._id }, update: { $set: item } } }
                    : { insertOne: { document: item } }
            );
        }
        stale.push(...docs.map(({ _id }) => _id));
    }
    if (!allowDeletes && stale.length > existing.length * MAX_DELETE_SHARE) {
        throw new Error(
            `The CSV would delete ${stale.length} of ${existing.length} menu items, more than ${MAX_DELETE_SHARE * 100}%; ` +
                "nothing was changed. Set MENU_IMPORT_ALLOW_DELETES=true if that is intended."
        );
    }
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
