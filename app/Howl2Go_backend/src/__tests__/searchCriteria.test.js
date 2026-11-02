import { describe, test } from "@jest/globals";
import assert from "node:assert/strict";
import {
    normalizeCriteria,
    canonicalCompany,
    hasSearchCriteria,
} from "../utils/searchCriteria.js";

describe("normalizeCriteria", () => {
    test("keeps valid nutrient ranges and converts numeric strings", () => {
        assert.deepEqual(
            normalizeCriteria({ calories: { max: "500" }, protein: { min: 30, max: "x" } }),
            { calories: { max: 500 }, protein: { min: 30 } }
        );
    });

    test("drops fields the search does not support", () => {
        assert.deepEqual(normalizeCriteria({ spice_level: { min: 3 }, mood: "happy" }), {});
    });

    test("drops invalid ranges", () => {
        assert.deepEqual(normalizeCriteria({ calories: 500, protein: {} }), {});
    });

    test("turns generic item names into categories", () => {
        assert.deepEqual(normalizeCriteria({ item: { name: "Desserts" } }), {
            categories: ["dessert"],
        });
        assert.deepEqual(normalizeCriteria({ item: "Big Mac" }), {
            item: { name: "Big Mac" },
        });
    });

    test("keeps only known categories, tags and sort options", () => {
        assert.deepEqual(
            normalizeCriteria({
                categories: ["burger", "soup", "drinks"],
                excludeCategories: ["burger", "dessert"],
                tags: ["spicy", "organic"],
                excludeTags: "fried",
                sortBy: "tastiest",
            }),
            {
                categories: ["burger", "drink"],
                excludeCategories: ["dessert"],
                tags: ["spicy"],
                excludeTags: ["fried"],
            }
        );
    });

    test("maps restaurant names to the names in the dataset", () => {
        assert.deepEqual(normalizeCriteria({ company: "mcdonalds" }), {
            company: { name: "McDonald’s" },
        });
        assert.deepEqual(normalizeCriteria({ company: { name: "Wendy's" } }), {
            company: { name: "Wendy’s" },
        });
    });

    test("keeps a short explanation", () => {
        const result = normalizeCriteria({ explanation: `  ${"a".repeat(300)}  ` });
        assert.equal(result.explanation.length, 200);
    });

    test("returns an empty object for non-object input", () => {
        assert.deepEqual(normalizeCriteria(null), {});
        assert.deepEqual(normalizeCriteria([]), {});
        assert.deepEqual(normalizeCriteria("burger"), {});
    });
});

describe("canonicalCompany", () => {
    test.each([
        ["mcdonalds", "McDonald’s"],
        ["McDonald's", "McDonald’s"],
        ["burger king", "Burger King"],
        ["kfc", "KFC"],
        ["Taco Bell", "Taco Bell"],
        ["Integration Test Kitchen", "Integration Test Kitchen"],
    ])("%s → %s", (input, expected) => {
        assert.equal(canonicalCompany(input), expected);
    });
});

describe("hasSearchCriteria", () => {
    test("is false for empty criteria or an explanation alone", () => {
        assert.equal(hasSearchCriteria({}), false);
        assert.equal(hasSearchCriteria(undefined), false);
        assert.equal(hasSearchCriteria({ explanation: "Nothing to search" }), false);
    });

    test("is true when there is a filter or a sort", () => {
        assert.equal(hasSearchCriteria({ tags: ["spicy"] }), true);
        assert.equal(hasSearchCriteria({ sortBy: "protein_desc" }), true);
    });
});
