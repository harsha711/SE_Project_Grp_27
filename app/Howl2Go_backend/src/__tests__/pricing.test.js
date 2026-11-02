import { describe, test } from "@jest/globals";
import assert from "node:assert/strict";
import {
    calculatePrice,
    priceToCalorieRange,
    MIN_PRICE,
    MAX_PRICE,
} from "../utils/pricing.js";

describe("calculatePrice", () => {
    test("charges $0.01 per calorie", () => {
        assert.equal(calculatePrice(450), 4.5);
    });

    test("uses the minimum price for low or missing calories", () => {
        assert.equal(calculatePrice(50), MIN_PRICE);
        assert.equal(calculatePrice(0), MIN_PRICE);
        assert.equal(calculatePrice(null), MIN_PRICE);
    });

    test("caps the price at the maximum", () => {
        assert.equal(calculatePrice(2500), MAX_PRICE);
    });
});

describe("priceToCalorieRange", () => {
    test("converts a max price to a max calorie count", () => {
        assert.deepEqual(priceToCalorieRange({ max: 8 }), { max: 800 });
    });

    test("converts a min price to a min calorie count", () => {
        assert.deepEqual(priceToCalorieRange({ min: 5 }), { min: 500 });
    });

    test("converts a price range to a calorie range", () => {
        assert.deepEqual(priceToCalorieRange({ min: 5, max: 8 }), {
            min: 500,
            max: 800,
        });
    });

    test("returns no constraint when every item is within the price", () => {
        assert.deepEqual(priceToCalorieRange({ max: 20 }), {});
        assert.deepEqual(priceToCalorieRange({ max: MAX_PRICE }), {});
        assert.deepEqual(priceToCalorieRange({ min: 1 }), {});
    });

    test("returns null when no item can match", () => {
        assert.equal(priceToCalorieRange({ max: 1.5 }), null);
        assert.equal(priceToCalorieRange({ min: 20 }), null);
    });
});
