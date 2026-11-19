import Groq from "groq-sdk/index.mjs";
import { APIError, APIConnectionError } from "groq-sdk/error.mjs";
import { config } from "../config/env.js";
import { priceToCalorieRange } from "../utils/pricing.js";
import { normalizeCriteria } from "../utils/searchCriteria.js";

/**
 * LLM Service for parsing natural language food queries
 * Converts user prompts into structured nutritional criteria
 */

/**
 * Build a regex source that matches a name literally, treating straight and
 * curly apostrophes as the same (the dataset uses "McDonald’s")
 * @param {string} name - Name to match
 * @returns {string} - Regex source
 */
const toNameRegex = (name) =>
    name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['’]/g, "['’]");

export class ProviderUnavailableError extends Error {
    constructor(cause) {
        super("Recommendation service is temporarily unavailable. Please try again later.", { cause });
        this.name = "ProviderUnavailableError";
    }
}

class LLMService {
    constructor() {
        this.client = null;
        this.model = "qwen/qwen3.8-27b";
        this.initialized = false;
    }

    /**
     * Initialize the Groq client
     * @throws {Error} if GROQ_API_KEY is not set
     */
    initialize() {
        if (this.initialized) {
            return;
        }

        const apiKey = config.groq.apiKey;
        if (!apiKey) {
            throw new Error(
                "GROQ_API_KEY environment variable is not set. " +
                    "Please set it in your .env file: GROQ_API_KEY=your-key-here"
            );
        }

        this.client = new Groq({ apiKey });
        this.initialized = true;
    }

    /**
     * Build the prompt for the LLM
     * @param {string} userPrompt - The user's natural language query
     * @returns {string} - Formatted prompt for the LLM
     */
    buildPrompt(userPrompt) {
        return `You turn a fast food search into a JSON object of search criteria. Users often describe a goal, mood or situation instead of nutrients; translate it into concrete criteria that would give them sensible recommendations.

Respond with only a JSON object using these optional fields (omit anything that does not apply):
{
  "calories": {"min": number, "max": number},
  "protein": {"min": number, "max": number},
  "totalFat", "saturatedFat", "transFat", "carbs", "fiber", "sugars": {"min": number, "max": number} (grams),
  "sodium", "cholesterol": {"min": number, "max": number} (milligrams),
  "price": {"min": number, "max": number} (US dollars),
  "item": {"name": "specific menu item or ingredient, e.g. Big Mac, Whopper, nuggets, taco, fries"},
  "company": {"name": "one of McDonald's, Burger King, Wendy's, KFC, Taco Bell, Pizza Hut"},
  "categories": [one or more of "burger", "chicken", "pizza", "mexican", "sandwich", "salad", "breakfast", "side", "dessert", "drink", "condiment", "entree"],
  "excludeCategories": [categories to leave out],
  "tags": [any of "spicy", "vegetarian", "fried", "grilled"],
  "excludeTags": [tags to leave out],
  "sortBy": one of "protein_desc", "protein_per_calorie_desc", "calories_asc", "calories_desc", "price_asc", "sugars_asc", "sugars_desc", "carbs_asc", "fat_asc", "sodium_asc", "fiber_desc",
  "explanation": "one short sentence telling the user how you read their request"
}

Guidelines:
- Use "categories" for kinds of food (burgers, desserts, breakfast, drinks, salads, pizza) and "item" only for a specific item or ingredient.
- Drinks and condiments are left out automatically unless the user asks for them.
- Pick the "sortBy" that best matches what the user cares about most.
- Interpret vague requests. For example:
  - post-workout, gains, muscle → protein min 25, sortBy protein_desc
  - diet, losing weight, light, not too heavy → calories max 500, sortBy protein_per_calorie_desc
  - filling but not too many calories → calories max 600, protein min 20, sortBy protein_per_calorie_desc
  - really hungry, starving, big meal → calories min 700, sortBy protein_desc
  - healthy, clean → calories max 600, saturatedFat max 8, sodium max 1200, excludeTags ["fried"], sortBy protein_per_calorie_desc
  - heart healthy → saturatedFat max 6, sodium max 900, excludeTags ["fried"], sortBy sodium_asc
  - keto, low carb → carbs max 15 (keto) or 30 (low carb), sortBy carbs_asc
  - diabetic friendly → sugars max 8, carbs max 45, sortBy sugars_asc
  - something sweet, treat, sweet tooth → categories ["dessert"], sortBy sugars_desc
  - comfort food → categories ["burger", "chicken", "pizza"], tags ["fried"] only if they say fried
  - spicy, hot → tags ["spicy"]
  - vegetarian, meatless → tags ["vegetarian"], excludeCategories ["dessert"] unless they ask for dessert
  - cheap, budget → price max 5, sortBy price_asc
  - snack → calories max 350
  - lunch or dinner → excludeCategories ["breakfast", "dessert", "side"]
- When the user gives exact numbers, use them as given.

Examples:
"at least 30g of protein and under 500 calories" → {"protein": {"min": 30}, "calories": {"max": 500}, "sortBy": "protein_desc", "explanation": "Items with 30g+ protein under 500 calories."}
"I just finished a workout" → {"protein": {"min": 25}, "sortBy": "protein_desc", "explanation": "High-protein picks to help you recover."}
"healthy lunch" → {"calories": {"max": 600}, "saturatedFat": {"max": 8}, "sodium": {"max": 1200}, "excludeTags": ["fried"], "excludeCategories": ["breakfast", "dessert", "side"], "sortBy": "protein_per_calorie_desc", "explanation": "Lighter, non-fried meals with good protein for the calories."}
"something sweet" → {"categories": ["dessert"], "sortBy": "sugars_desc", "explanation": "Desserts and sweet treats."}
"spicy chicken from KFC" → {"categories": ["chicken"], "tags": ["spicy"], "company": {"name": "KFC"}, "sortBy": "protein_desc", "explanation": "Spicy chicken from KFC."}
"Big Mac" → {"item": {"name": "Big Mac"}, "explanation": "The Big Mac."}
"vegetarian breakfast under $4" → {"categories": ["breakfast"], "tags": ["vegetarian"], "price": {"max": 4}, "sortBy": "price_asc", "explanation": "Meat-free breakfast items under $4."}
"a cold drink with no sugar" → {"categories": ["drink"], "sugars": {"max": 0}, "explanation": "Sugar-free drinks."}

If the request has nothing to do with food or eating, respond with {}.

User request: ${userPrompt}
`;
    }

    /**
     * Parse natural language query into structured criteria
     * @param {string} userPrompt - The user's natural language query
     * @returns {Promise<Object>} - Parsed nutritional criteria as JSON object
     * @throws {Error} if API call fails or response is invalid
     */
    async parseQuery(userPrompt) {
        this.initialize();

        if (!userPrompt || typeof userPrompt !== "string") {
            throw new Error("User prompt must be a non-empty string");
        }

        try {
            const response = await this.client.chat.completions.create({
                model: this.model,
                messages: [
                    {
                        role: "system",
                        content:
                            "You are a food search assistant that turns natural language requests into search criteria and outputs only valid JSON.",
                    },
                    {
                        role: "user",
                        content: this.buildPrompt(userPrompt),
                    },
                ],
                temperature: 0.1,
                max_tokens: 800,
                response_format: { type: "json_object" },
            });

            const content = response.choices[0].message.content;

            // Parse the JSON response, ignoring any reasoning the model emits
            let parsedCriteria;
            try {
                parsedCriteria = JSON.parse(
                    content.replace(/<think>[\s\S]*?<\/think>/g, "").trim()
                );
            } catch {
                throw new Error(
                    `Failed to parse LLM response as JSON: ${content}`
                );
            }

            return {
                success: true,
                criteria: normalizeCriteria(parsedCriteria),
                rawResponse: content,
            };
        } catch (error) {
            // SDK response bodies and headers are untrusted and may contain sensitive data.
            console.error("LLM Service Error:", error.name);
            if (error instanceof APIConnectionError ||
                (error instanceof APIError &&
                 (error.status === 429 || (error.status >= 500 && error.status <= 599)))) {
                throw new ProviderUnavailableError(error);
            }
            throw new Error(`Failed to parse query: ${error.message}`, { cause: error });
        }
    }

    /**
     * Convert LLM criteria to MongoDB query
     * @param {Object} criteria - Parsed criteria from LLM
     * @returns {Object} - MongoDB query object
     */
    buildMongoQuery(criteria) {
        const query = {};

        // Map of criteria fields to database fields
        const fieldMapping = {
            company: "company",
            item: "item",
            calories: "calories",
            protein: "protein",
            totalFat: "totalFat",
            carbs: "carbs",
            fiber: "fiber",
            sugars: "sugars",
            sodium: "sodium",
            cholesterol: "cholesterol",
            saturatedFat: "saturatedFat",
            transFat: "transFat",
            caloriesFromFat: "caloriesFromFat",
        };

        for (const [criteriaField, dbField] of Object.entries(fieldMapping)) {
            if (criteria[criteriaField]) {
                // Handle text-based fields (company and item) with regex search
                if (criteriaField === "company" || criteriaField === "item") {
                    const constraint = criteria[criteriaField];
                    // If it has a 'name' property, do a case-insensitive regex search
                    if (constraint.name) {
                        query[dbField] = {
                            $regex: toNameRegex(constraint.name),
                            $options: "i", // case-insensitive
                        };
                    }
                    continue;
                }
                const constraint = criteria[criteriaField];

                if (
                    constraint.min !== undefined &&
                    constraint.max !== undefined
                ) {
                    query[dbField] = {
                        $gte: constraint.min,
                        $lte: constraint.max,
                    };
                } else if (constraint.min !== undefined) {
                    query[dbField] = { $gte: constraint.min };
                } else if (constraint.max !== undefined) {
                    query[dbField] = { $lte: constraint.max };
                }
            }
        }

        if (criteria.categories?.length) {
            query.category = { $in: criteria.categories };
        } else if (criteria.excludeCategories?.length) {
            query.category = { $nin: criteria.excludeCategories };
        }

        if (criteria.tags?.length || criteria.excludeTags?.length) {
            query.tags = {};
            if (criteria.tags?.length) query.tags.$all = criteria.tags;
            if (criteria.excludeTags?.length) query.tags.$nin = criteria.excludeTags;
        }

        // Price is derived from calories (see utils/pricing.js), so a price
        // range becomes a calorie range, intersected with any calorie limit
        if (criteria.price) {
            const range = priceToCalorieRange(criteria.price);
            if (range === null) {
                query.calories = { $lt: 0 }; // No item can match
            } else {
                const calories = { ...query.calories };
                if (range.min !== undefined) {
                    calories.$gte = Math.max(calories.$gte ?? range.min, range.min);
                }
                if (range.max !== undefined) {
                    calories.$lte = Math.min(calories.$lte ?? range.max, range.max);
                }
                if (Object.keys(calories).length > 0) {
                    query.calories = calories;
                }
            }
        }

        return query;
    }
}

// Export singleton instance
export const llmService = new LLMService();
