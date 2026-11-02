import { CATEGORIES, TAGS } from "./foodClassifier.js";

/**
 * Validation and cleanup of the criteria the LLM extracts from a query.
 * Anything outside this schema is dropped, so a made-up field can never turn
 * into an unfiltered search over the whole menu.
 */

export const NUMERIC_FIELDS = [
    "calories",
    "caloriesFromFat",
    "totalFat",
    "saturatedFat",
    "transFat",
    "cholesterol",
    "sodium",
    "carbs",
    "fiber",
    "sugars",
    "protein",
    "price",
];

export const SORT_OPTIONS = [
    "protein_desc",
    "protein_per_calorie_desc",
    "calories_asc",
    "calories_desc",
    "price_asc",
    "sugars_asc",
    "sugars_desc",
    "carbs_asc",
    "fat_asc",
    "sodium_asc",
    "fiber_desc",
];

export const COMPANIES = [
    "McDonald’s",
    "Burger King",
    "Wendy’s",
    "KFC",
    "Taco Bell",
    "Pizza Hut",
];

// Generic food words the LLM may send as an item name; they are categories
const CATEGORY_SYNONYMS = {
    burger: "burger",
    burgers: "burger",
    hamburger: "burger",
    hamburgers: "burger",
    chicken: "chicken",
    pizza: "pizza",
    mexican: "mexican",
    sandwich: "sandwich",
    sandwiches: "sandwich",
    salad: "salad",
    salads: "salad",
    breakfast: "breakfast",
    side: "side",
    sides: "side",
    dessert: "dessert",
    desserts: "dessert",
    sweets: "dessert",
    drink: "drink",
    drinks: "drink",
    beverage: "drink",
    beverages: "drink",
    condiment: "condiment",
    condiments: "condiment",
    sauce: "condiment",
    sauces: "condiment",
    entree: "entree",
};

const simplify = (value) => String(value).toLowerCase().replace(/[^a-z0-9]/g, "");

const toNumber = (value) => {
    const number = typeof value === "string" ? Number(value.trim()) : value;
    return typeof number === "number" && Number.isFinite(number) ? number : undefined;
};

const toList = (value) => {
    if (value === undefined || value === null) return [];
    return Array.isArray(value) ? value : [value];
};

const toCategory = (value) => {
    if (typeof value !== "string") return undefined;
    const key = value.trim().toLowerCase();
    if (CATEGORIES.includes(key)) return key;
    return CATEGORY_SYNONYMS[key];
};

/**
 * Map a restaurant name the user typed to the name used in the dataset
 * @param {string} name - e.g. "mcdonalds", "McDonald's", "wendys"
 * @returns {string} - Canonical company name, or the input if unknown
 */
export const canonicalCompany = (name) => {
    const key = simplify(name);
    if (!key) return name;
    const match = COMPANIES.find((company) => {
        const companyKey = simplify(company);
        return companyKey === key || companyKey.startsWith(key) || key.startsWith(companyKey);
    });
    return match || name;
};

const toRange = (value) => {
    if (!value || typeof value !== "object") return undefined;
    const range = {};
    const min = toNumber(value.min);
    const max = toNumber(value.max);
    if (min !== undefined) range.min = min;
    if (max !== undefined) range.max = max;
    return Object.keys(range).length > 0 ? range : undefined;
};

const toName = (value) => {
    const name = typeof value === "string" ? value : value?.name;
    return typeof name === "string" && name.trim() ? name.trim() : undefined;
};

const uniqueValid = (values, mapper) => [
    ...new Set(values.map(mapper).filter((value) => value !== undefined)),
];

/**
 * Clean up raw LLM output into the criteria the search understands
 * @param {Object} raw - Parsed JSON from the LLM
 * @returns {Object} - Normalized criteria (empty object if nothing usable)
 */
export const normalizeCriteria = (raw) => {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};

    const criteria = {};

    for (const field of NUMERIC_FIELDS) {
        const range = toRange(raw[field]);
        if (range) criteria[field] = range;
    }

    const categories = uniqueValid(toList(raw.categories), toCategory);

    const itemName = toName(raw.item);
    if (itemName) {
        const category = toCategory(itemName);
        if (category) {
            if (!categories.includes(category)) categories.push(category);
        } else {
            criteria.item = { name: itemName };
        }
    }

    const companyName = toName(raw.company);
    if (companyName) criteria.company = { name: canonicalCompany(companyName) };

    if (categories.length > 0) criteria.categories = categories;

    const excludeCategories = uniqueValid(toList(raw.excludeCategories), toCategory).filter(
        (category) => !categories.includes(category)
    );
    if (excludeCategories.length > 0) criteria.excludeCategories = excludeCategories;

    const toTag = (tag) => (TAGS.includes(tag) ? tag : undefined);
    const tags = uniqueValid(toList(raw.tags), toTag);
    if (tags.length > 0) criteria.tags = tags;

    const excludeTags = uniqueValid(toList(raw.excludeTags), toTag).filter(
        (tag) => !tags.includes(tag)
    );
    if (excludeTags.length > 0) criteria.excludeTags = excludeTags;

    if (SORT_OPTIONS.includes(raw.sortBy)) criteria.sortBy = raw.sortBy;

    if (typeof raw.explanation === "string" && raw.explanation.trim()) {
        criteria.explanation = raw.explanation.trim().slice(0, 200);
    }

    return criteria;
};

/**
 * Whether the criteria describe a search (an explanation alone does not)
 * @param {Object} criteria - Normalized criteria
 * @returns {boolean}
 */
export const hasSearchCriteria = (criteria) =>
    Object.keys(criteria || {}).some((key) => key !== "explanation");
