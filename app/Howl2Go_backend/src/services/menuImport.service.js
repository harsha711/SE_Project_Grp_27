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
// Anything else that isn't a number is an error, so a typo can't quietly erase a value.
const parseNumber = (value, column) => {
    const text = (value ?? "").trim();
    if (text === "" || /^<\d+(\.\d+)?$/.test(text)) {
        return null;
    }
    const parsed = Number(text);
    if (!Number.isFinite(parsed)) {
        throw new Error(`${column} is "${text}", not a number`);
    }
    return parsed;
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
                })
            )
            .on("headers", (headers) => {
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
            .on("error", reject)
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
