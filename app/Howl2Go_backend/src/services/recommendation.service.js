import FastFoodItem from "../models/FastFoodItem.js";
import { llmService } from "./llm.service.js";
import { NON_MEAL_CATEGORIES } from "../utils/foodClassifier.js";
import { NUMERIC_FIELDS } from "../utils/searchCriteria.js";
import { calculatePrice } from "../utils/pricing.js";

export const DEFAULT_LIMIT = 30;
export const MAX_LIMIT = 100;

// Value to rank by and direction (1 ascending, -1 descending) for each sortBy
const SORTS = {
    protein_desc: [(item) => item.protein, -1],
    protein_per_calorie_desc: [
        (item) =>
            item.protein == null || item.calories == null
                ? null
                : item.protein / Math.max(item.calories, 1),
        -1,
    ],
    calories_asc: [(item) => item.calories, 1],
    calories_desc: [(item) => item.calories, -1],
    price_asc: [(item) => item.price, 1],
    sugars_asc: [(item) => item.sugars, 1],
    sugars_desc: [(item) => item.sugars, -1],
    carbs_asc: [(item) => item.carbs, 1],
    fat_asc: [(item) => item.totalFat, 1],
    sodium_asc: [(item) => item.sodium, 1],
    fiber_desc: [(item) => item.fiber, -1],
};

/**
 * Pick how to rank results: the LLM's choice, otherwise a guess from the
 * constraints the user gave
 * @param {Object} criteria - Normalized criteria
 * @returns {string|null} - A key of SORTS, or null to keep database order
 */
export const resolveSortBy = (criteria) => {
    if (criteria.sortBy && SORTS[criteria.sortBy]) return criteria.sortBy;
    if (criteria.protein?.min !== undefined) return "protein_desc";
    if (criteria.calories?.max !== undefined) return "calories_asc";
    if (criteria.totalFat?.max !== undefined) return "fat_asc";
    if (criteria.price?.max !== undefined) return "price_asc";
    return null;
};

/**
 * Sort items in place by a sortBy key; items missing the value go last
 * @param {Array} items - Items with price already attached
 * @param {string|null} sortBy - Key of SORTS
 * @returns {Array} - The same array, sorted
 */
export const sortItems = (items, sortBy) => {
    if (!sortBy || !SORTS[sortBy]) return items;
    const [valueOf, direction] = SORTS[sortBy];
    return items.sort((a, b) => {
        const left = valueOf(a);
        const right = valueOf(b);
        if (left == null && right == null) return 0;
        if (left == null) return 1;
        if (right == null) return -1;
        return (left - right) * direction;
    });
};

/**
 * Drop repeated menu entries (same restaurant and item name)
 * @param {Array} items - Items to filter
 * @returns {Array} - Items without duplicates, first occurrence kept
 */
export const dedupeItems = (items) => {
    const seen = new Set();
    return items.filter((item) => {
        const key = `${item.company}|${item.item}`.toLowerCase().replace(/[^a-z0-9|]/g, "");
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
};

/**
 * Leave drinks and condiments out unless the user asked for a kind of food
 * or a specific item
 * @param {Object} mongoQuery - Query built from the criteria
 * @param {Object} criteria - Normalized criteria
 * @returns {Object} - Query with the default exclusions applied
 */
export const withDefaultFilters = (mongoQuery, criteria) => {
    if (criteria.categories?.length || criteria.item) return mongoQuery;
    const excluded = new Set([...(mongoQuery.category?.$nin || []), ...NON_MEAL_CATEGORIES]);
    return { ...mongoQuery, category: { $nin: [...excluded] } };
};

const findItems = async (mongoQuery, criteria) => {
    const items = await FastFoodItem.find(withDefaultFilters(mongoQuery, criteria)).lean();
    return items.map((item) => ({ ...item, price: calculatePrice(item.calories) }));
};

/**
 * Find, rank and trim recommendations for the parsed criteria. When nothing
 * matches, the numeric limits are dropped and the closest options returned.
 * @param {Object} criteria - Normalized criteria
 * @param {Object} mongoQuery - Query built from the criteria
 * @param {number} [limit] - Maximum number of results
 * @returns {Promise<{recommendations: Array, relaxed: boolean}>}
 */
export const getRecommendations = async (criteria, mongoQuery, limit = DEFAULT_LIMIT) => {
    let items = await findItems(mongoQuery, criteria);
    let relaxed = false;

    const hasNumericLimits = NUMERIC_FIELDS.some((field) => criteria[field]);
    if (items.length === 0 && hasNumericLimits) {
        const looser = Object.fromEntries(
            Object.entries(criteria).filter(([field]) => !NUMERIC_FIELDS.includes(field))
        );
        items = await findItems(llmService.buildMongoQuery(looser), looser);
        relaxed = items.length > 0;
    }

    const ranked = dedupeItems(sortItems(items, resolveSortBy(criteria)));
    return { recommendations: ranked.slice(0, limit), relaxed };
};
