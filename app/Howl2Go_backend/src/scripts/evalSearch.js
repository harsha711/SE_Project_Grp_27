import mongoose from "mongoose";
import connectDB from "../config/database.js";
import { llmService } from "../services/llm.service.js";
import { getRecommendations } from "../services/recommendation.service.js";
import { hasSearchCriteria } from "../utils/searchCriteria.js";

/**
 * Search quality check: runs realistic, often vague queries through the real
 * LLM and database and checks each result list makes sense. Needs
 * GROQ_API_KEY and an imported, enriched database. Run with
 * `npm run eval:search`; it is not part of `npm test` because it calls Groq.
 */

const TOP = 5;

const top = (items) => items.slice(0, TOP);
const all = (check) => (items) => items.length > 0 && top(items).every(check);
const hasTag = (tag) => (item) => item.tags?.includes(tag);
const inCategory = (...categories) => (item) => categories.includes(item.category);

const CASES = [
    ["I just finished a workout", all((item) => item.protein >= 25)],
    ["I'm on a diet", all((item) => item.calories <= 600)],
    ["healthy lunch", all((item) => !hasTag("fried")(item) && !inCategory("breakfast", "dessert")(item))],
    ["something filling but not too many calories", all((item) => item.calories <= 650 && item.protein >= 15)],
    ["I'm really hungry", all((item) => item.calories >= 700)],
    ["something sweet", all(inCategory("dessert"))],
    ["something spicy", all(hasTag("spicy"))],
    ["vegetarian options", all(hasTag("vegetarian"))],
    ["keto friendly", all((item) => item.carbs <= 20)],
    ["low carb", all((item) => item.carbs <= 35)],
    ["heart healthy", all((item) => !hasTag("fried")(item))],
    ["comfort food", all(inCategory("burger", "chicken", "pizza"))],
    ["breakfast", all(inCategory("breakfast"))],
    ["a drink", all(inCategory("drink"))],
    ["pizza", all(inCategory("pizza"))],
    ["something from mcdonald's", all((item) => item.company === "McDonald’s")],
    [
        "McDonald's burger under 500 calories",
        all((item) => item.company === "McDonald’s" && item.category === "burger" && item.calories <= 500),
    ],
    ["Big Mac", (items) => /big mac/i.test(items[0]?.item)],
    ["cheap spicy chicken", all((item) => hasTag("spicy")(item) && item.category === "chicken" && item.price <= 6)],
    ["what's the weather today", null],
];

const runCase = async (query, check) => {
    const { criteria } = await llmService.parseQuery(query);
    if (check === null) {
        return { passed: !hasSearchCriteria(criteria), criteria, items: [] };
    }
    if (!hasSearchCriteria(criteria)) {
        return { passed: false, criteria, items: [] };
    }
    const { recommendations } = await getRecommendations(
        criteria,
        llmService.buildMongoQuery(criteria)
    );
    return { passed: check(recommendations), criteria, items: recommendations };
};

const evaluate = async () => {
    await connectDB();
    let failures = 0;

    for (const [query, check] of CASES) {
        try {
            const { passed, criteria, items } = await runCase(query, check);
            if (!passed) failures += 1;
            console.log(`${passed ? "✅" : "❌"} ${query}`);
            if (!passed) {
                console.log(`   criteria: ${JSON.stringify(criteria)}`);
                top(items).forEach((item) =>
                    console.log(`   - ${item.company} | ${item.item} | ${item.calories} cal, ${item.protein}g protein`)
                );
            }
        } catch (error) {
            failures += 1;
            console.log(`❌ ${query}: ${error.message}`);
        }
    }

    console.log(`\n${CASES.length - failures}/${CASES.length} searches passed`);
    await mongoose.disconnect();
    process.exit(failures === 0 ? 0 : 1);
};

evaluate();
