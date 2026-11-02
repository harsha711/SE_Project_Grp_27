import { describe, test } from "@jest/globals";
import assert from "node:assert/strict";
import {
    resolveSortBy,
    sortItems,
    dedupeItems,
    withDefaultFilters,
} from "../services/recommendation.service.js";

const items = () => [
    { company: "A", item: "Shake", calories: 800, protein: 10, sugars: 90 },
    { company: "A", item: "Grilled Breast", calories: 200, protein: 38, sugars: 0 },
    { company: "B", item: "Burger", calories: 600, protein: 40, sugars: 9 },
    { company: "B", item: "Mystery", calories: null, protein: null, sugars: null },
];

describe("resolveSortBy", () => {
    test("uses the LLM's choice when valid", () => {
        assert.equal(resolveSortBy({ sortBy: "sugars_asc", protein: { min: 1 } }), "sugars_asc");
    });

    test("guesses from the constraints otherwise", () => {
        assert.equal(resolveSortBy({ protein: { min: 20 } }), "protein_desc");
        assert.equal(resolveSortBy({ calories: { max: 400 } }), "calories_asc");
        assert.equal(resolveSortBy({ price: { max: 5 } }), "price_asc");
        assert.equal(resolveSortBy({ categories: ["pizza"] }), null);
    });
});

describe("sortItems", () => {
    test("sorts descending and puts missing values last", () => {
        const names = sortItems(items(), "protein_desc").map((item) => item.item);
        assert.deepEqual(names, ["Burger", "Grilled Breast", "Shake", "Mystery"]);
    });

    test("ranks by protein per calorie", () => {
        const names = sortItems(items(), "protein_per_calorie_desc").map((item) => item.item);
        assert.deepEqual(names, ["Grilled Breast", "Burger", "Shake", "Mystery"]);
    });

    test("keeps the order when there is nothing to sort by", () => {
        const names = sortItems(items(), null).map((item) => item.item);
        assert.deepEqual(names, ["Shake", "Grilled Breast", "Burger", "Mystery"]);
    });
});

describe("dedupeItems", () => {
    test("removes repeated restaurant and item pairs", () => {
        const result = dedupeItems([
            { company: "Burger King", item: "Hamburger", calories: 240 },
            { company: "Burger King", item: "Hamburger ", calories: 240 },
            { company: "Wendy’s", item: "Hamburger", calories: 250 },
        ]);
        assert.equal(result.length, 2);
    });
});

describe("withDefaultFilters", () => {
    test("leaves drinks and condiments out by default", () => {
        assert.deepEqual(withDefaultFilters({ protein: { $gte: 20 } }, { protein: { min: 20 } }), {
            protein: { $gte: 20 },
            category: { $nin: ["drink", "condiment"] },
        });
    });

    test("merges with categories the user excluded", () => {
        const query = withDefaultFilters(
            { category: { $nin: ["dessert"] } },
            { excludeCategories: ["dessert"] }
        );
        assert.deepEqual(query.category.$nin.sort(), ["condiment", "dessert", "drink"]);
    });

    test("does not filter when categories or an item are requested", () => {
        const byCategory = { category: { $in: ["drink"] } };
        assert.equal(withDefaultFilters(byCategory, { categories: ["drink"] }), byCategory);
        const byItem = { item: { $regex: "coke" } };
        assert.equal(withDefaultFilters(byItem, { item: { name: "coke" } }), byItem);
    });
});
