import { describe, test } from "@jest/globals";
import assert from "node:assert/strict";
import { classifyItem } from "../utils/foodClassifier.js";

describe("classifyItem categories", () => {
    test.each([
        ["Big Mac®", "burger"],
        ["Triple Whopper® Sandwich", "burger"],
        ["Baconator Fries", "side"],
        ["Chicken McNuggets® (10 piece)", "chicken"],
        ["Chicken Pot Pie", "chicken"],
        ["Pan Pizza Slices Pepperoni Medium", "pizza"],
        ["Crunchy Taco Supreme®", "mexican"],
        ["Sausage Burrito", "breakfast"],
        ["Hotcakes", "breakfast"],
        ["BK™ Ultimate Breakfast Platter", "breakfast"],
        ["Premium Southwest Salad with Grilled Chicken", "salad"],
        ["Potato Salad (Family)", "side"],
        ["Large French Fries", "side"],
        ["Chocolate Triple Thick® Shake (12 fl oz cup)", "dessert"],
        ["Latte with Sugar Free Vanilla Syrup (Small)", "drink"],
        ["Diet Coke® (Medium)", "drink"],
        ["Ranch Dipping Sauce (1 oz)", "condiment"],
        ["Hotcake Syrup", "condiment"],
        ["Garden Side Salad – w/o dressing", "salad"],
        ["Filet-O-Fish®", "sandwich"],
        ["Chili, Small", "entree"],
    ])("%s → %s", (item, category) => {
        assert.equal(classifyItem(item).category, category);
    });
});

describe("classifyItem tags", () => {
    test("marks spicy items", () => {
        assert.ok(classifyItem("Chicken Littles – Nashville Hot").tags.includes("spicy"));
        assert.ok(!classifyItem("Hot Chocolate (Medium)").tags.includes("spicy"));
    });

    test("marks meat-free food as vegetarian", () => {
        assert.ok(classifyItem("IMPOSSIBLE Whopper® Sandwich").tags.includes("vegetarian"));
        assert.ok(classifyItem("Bean Burrito (V)").tags.includes("vegetarian"));
        assert.ok(classifyItem("Premium Caesar Salad (without chicken)").tags.includes("vegetarian"));
    });

    test("does not mark meat dishes as vegetarian", () => {
        for (const item of [
            "Big Mac®",
            "Crunchy Taco",
            "Nacho Fries BellGrande®",
            "Premium Bacon Ranch Salad (without chicken)",
            "Green Beans",
        ]) {
            assert.ok(!classifyItem(item).tags.includes("vegetarian"), item);
        }
    });

    test("uses the restaurant for recipe-specific rules", () => {
        assert.ok(!classifyItem("Small French Fries", "McDonald’s").tags.includes("vegetarian"));
        assert.ok(classifyItem("French Fries – small", "Burger King").tags.includes("vegetarian"));
    });

    test("does not tag drinks or condiments as vegetarian", () => {
        assert.deepEqual(classifyItem("Diet Coke® (Medium)").tags, []);
    });

    test("marks fried and grilled items", () => {
        assert.ok(classifyItem("Spicy Crispy Chicken Sandwich").tags.includes("fried"));
        assert.ok(classifyItem("Drumstick").tags.includes("fried"));
        const grilled = classifyItem("KENTUCKY GRILLED CHICKEN Drumstick").tags;
        assert.ok(grilled.includes("grilled"));
        assert.ok(!grilled.includes("fried"));
    });
});
