import { describe, test, expect, beforeAll, beforeEach, afterAll } from "@jest/globals";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";
import mongoose from "mongoose";
import connectDB from "../config/database.js";
import FastFoodItem from "../models/FastFoodItem.js";
import { parseMenuCsv, syncMenu } from "../services/menuImport.service.js";

const CSV = path.join(path.dirname(fileURLToPath(import.meta.url)), "../../../data/fast-food/FastFoodNutritionMenuV3.csv");

const ids = async () => (await FastFoodItem.find({}, "_id").sort({ _id: 1 }).lean()).map(({ _id }) => String(_id));
const drink = (calories) => ({ company: "Burger King", item: "16 fl oz", category: "drink", tags: [], calories });

describe("parseMenuCsv", () => {
    let dir;
    beforeAll(() => {
        dir = fs.mkdtempSync(path.join(os.tmpdir(), "menu-"));
    });
    afterAll(() => fs.rmSync(dir, { recursive: true, force: true }));

    test("reads every menu row, keeping rows that share a name", async () => {
        const items = await parseMenuCsv(CSV);
        expect(items).toHaveLength(1146);
        expect(items.filter(({ company, item }) => company === "Burger King" && item === "16 fl oz").length).toBeGreaterThan(1);
    });

    test("rejects a missing file", async () => {
        await expect(parseMenuCsv(path.join(dir, "missing.csv"))).rejects.toThrow(/ENOENT/);
    });

    // Writes a copy of the real CSV with one change, so only that change can make it fail
    const variant = (name, edit) => {
        const file = path.join(dir, name);
        fs.writeFileSync(file, edit(fs.readFileSync(CSV, "utf8")));
        return file;
    };

    test("rejects a file with no menu rows", async () => {
        const empty = variant("empty.csv", (text) => text.split("McDonald’s,Hamburger")[0]);
        await expect(parseMenuCsv(empty)).rejects.toThrow(/no menu items/);
    });

    test("rejects a renamed column instead of emptying that field", async () => {
        const renamed = variant("renamed.csv", (text) => text.replace('"Sodium \n(mg)"', "Sodium mg"));
        await expect(parseMenuCsv(renamed)).rejects.toThrow(/missing columns: Sodium \(mg\)/);
    });

    test("rejects a row with values but no item name", async () => {
        const unnamed = variant("unnamed.csv", (text) => text.replace("McDonald’s,Hamburger,", "McDonald’s,,"));
        await expect(parseMenuCsv(unnamed)).rejects.toThrow(/Company and Item are both required/);
    });

    test("rejects a row with a missing or extra cell, or an unclosed quote", async () => {
        const row = "McDonald’s,Hamburger,250,80,9,3.5,0.5,25,520,31,2,6,12,247.5";
        for (const [name, edited] of [
            ["short.csv", row.replace(/,247\.5$/, "")],
            ["long.csv", `${row},1`],
            ["unclosed.csv", row.replace("Hamburger", '"Hamburger')],
        ]) {
            const file = variant(name, (text) => text.replace(row, edited));
            await expect(parseMenuCsv(file)).rejects.toThrow(/data row 1: Row length does not match headers/);
        }
    });

    test("rejects a repeated column", async () => {
        const repeated = variant("repeated.csv", (text) => text.replace('"Sodium \n(mg)"', '"Calories"'));
        await expect(parseMenuCsv(repeated)).rejects.toThrow(/repeated columns: Calories/);
    });

    test("rejects a value that isn't a plain number, but keeps '<1' as unknown", async () => {
        for (const value of ["N/A", "-300", "0x12C", "1e3"]) {
            const typo = variant("typo.csv", (text) => text.replace("McDonald’s,Cheeseburger,300,", `McDonald’s,Cheeseburger,${value},`));
            await expect(parseMenuCsv(typo)).rejects.toThrow(`Calories is "${value}", not a number`);
        }
        const items = await parseMenuCsv(CSV);
        expect(items.find(({ company, item }) => company === "KFC" && item === "Coleslaw").cholesterol).toBeNull();
    });

    test("rejects a number too large to store instead of reading it as Infinity", async () => {
        const huge = "9".repeat(400);
        const overflow = variant("overflow.csv", (text) => text.replace("McDonald’s,Cheeseburger,300,", `McDonald’s,Cheeseburger,${huge},`));
        await expect(parseMenuCsv(overflow)).rejects.toThrow(/data row \d+: Calories has 400 characters, too large to store/);
        // The largest value that still fits is kept, and so are ordinary decimals
        const big = variant("big.csv", (text) => text.replace("McDonald’s,Cheeseburger,300,", `McDonald’s,Cheeseburger,${"9".repeat(308)}.5,`));
        const items = await parseMenuCsv(big);
        expect(Number.isFinite(items.find(({ company, item }) => company === "McDonald’s" && item === "Cheeseburger").calories)).toBe(true);
    });
});

describe("syncMenu", () => {
    let menu;
    let testDatabase = false;

    beforeAll(async () => {
        await connectDB();
        // Never point this at a real database: every test empties the menu. Jest always sets NODE_ENV=test,
        // so only the database name can tell a test database apart.
        const dbName = mongoose.connection.name;
        if (!dbName?.includes("test")) {
            throw new Error(`Refusing to run menu import tests against "${dbName}"`);
        }
        testDatabase = true;
        menu = await parseMenuCsv(CSV);
    });

    beforeEach(async () => {
        await FastFoodItem.deleteMany({});
    });

    // Runs even when beforeAll refused the database, so it must check too
    afterAll(async () => {
        if (testDatabase) {
            await FastFoodItem.deleteMany({});
        }
        await mongoose.connection.close();
    });

    test("fills an empty menu, then a second run changes nothing", async () => {
        expect(await syncMenu(menu)).toEqual({ total: 1146, inserted: 1146, updated: 0, deleted: 0 });
        const before = await ids();
        expect(await syncMenu(menu)).toEqual({ total: 1146, inserted: 0, updated: 0, deleted: 0 });
        expect(await ids()).toEqual(before);
    });

    test("keeps the _ids of a menu loaded by the old delete-and-insert import", async () => {
        await FastFoodItem.insertMany(menu);
        const before = await ids();
        expect(await syncMenu(menu)).toEqual({ total: 1146, inserted: 0, updated: 0, deleted: 0 });
        expect(await ids()).toEqual(before);
    });

    test("finishes a partial menu without touching the items already there", async () => {
        await FastFoodItem.insertMany(menu.slice(0, 300));
        const before = await ids();
        expect(await syncMenu(menu)).toEqual({ total: 1146, inserted: 846, updated: 0, deleted: 0 });
        expect((await ids()).slice(0, 300)).toEqual(before);
    });

    test("updates a changed row in place and deletes a removed one", async () => {
        await syncMenu(menu);
        const [first, removed] = await FastFoodItem.find({}).sort({ _id: 1 }).limit(2).lean();
        const changed = [{ ...menu[0], calories: (menu[0].calories ?? 0) + 1 }, ...menu.slice(2)];
        expect(await syncMenu(changed)).toEqual({ total: 1145, inserted: 0, updated: 1, deleted: 1 });
        expect(await FastFoodItem.findById(first._id).lean()).toMatchObject({ calories: changed[0].calories });
        expect(await FastFoodItem.findById(removed._id)).toBeNull();
    });

    test("refuses a CSV that would delete more than 5% of the menu, unless deletes are allowed", async () => {
        await syncMenu(menu);
        const before = await ids();
        // A file cut short after its first rows still parses
        await expect(syncMenu(menu.slice(0, 3))).rejects.toThrow("would delete 1143 of 1146 menu items");
        expect(await ids()).toEqual(before);
        // 57 deletes is just under 5% of 1146
        expect(await syncMenu(menu.slice(57))).toMatchObject({ deleted: 57 });
        expect(await syncMenu(menu.slice(0, 3), { allowDeletes: true })).toEqual({ total: 3, inserted: 3, updated: 0, deleted: 1089 });
    });

    const byId = async () =>
        (await FastFoodItem.find({}).sort({ _id: 1 }).lean()).map(({ _id, calories }) => [String(_id), calories]);

    test("rows that share a name keep their _ids when one is edited, added or removed", async () => {
        await syncMenu([drink(210), drink(0), drink(190)]);
        const [a, b, c] = await ids();
        expect(await syncMenu([drink(210), drink(5), drink(190)])).toMatchObject({ updated: 1, inserted: 0, deleted: 0 });
        expect(await byId()).toEqual([[a, 210], [b, 5], [c, 190]]);
        // Added in the middle: the others keep their _ids instead of shifting down
        expect(await syncMenu([drink(210), drink(0), drink(5), drink(190)])).toMatchObject({ updated: 0, inserted: 1, deleted: 0 });
        expect((await byId()).slice(0, 3)).toEqual([[a, 210], [b, 5], [c, 190]]);
        // Removed from the middle
        expect(await syncMenu([drink(210), drink(190)], { allowDeletes: true })).toMatchObject({ updated: 0, inserted: 0, deleted: 2 });
        expect(await byId()).toEqual([[a, 210], [c, 190]]);
    });

    test("an item deleted by hand from a group comes back without moving the others", async () => {
        await syncMenu(menu);
        const group = await FastFoodItem.find({ company: "Burger King", item: "16 fl oz" }).sort({ _id: 1 }).lean();
        await FastFoodItem.deleteOne({ _id: group[0]._id });
        const before = await ids();
        expect(await syncMenu(menu)).toEqual({ total: 1146, inserted: 1, updated: 0, deleted: 0 });
        expect((await ids()).filter((id) => before.includes(id))).toEqual(before);
    });
});
