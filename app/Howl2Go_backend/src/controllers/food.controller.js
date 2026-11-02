import {
    getRecommendations,
    DEFAULT_LIMIT,
    MAX_LIMIT,
} from "../services/recommendation.service.js";

/**
 * Get food recommendations based on natural language preferences
 * Results are filtered by the parsed criteria, ranked by what the user cares
 * about most, de-duplicated and limited
 *
 * @route POST /api/food/recommend
 * @body { query: string, limit?: number } - Natural language food query
 * @returns { success: boolean, query: string, criteria: object, explanation: string, relaxed: boolean, recommendations: array }
 */
export const recommendFood = async (req, res) => {
    try {
        const requestedLimit = parseInt(req.body.limit, 10);
        const limit =
            requestedLimit > 0 ? Math.min(requestedLimit, MAX_LIMIT) : DEFAULT_LIMIT;

        const { recommendations, relaxed } = await getRecommendations(
            req.parsedCriteria,
            req.mongoQuery || {},
            limit
        );

        let message = `Here are ${recommendations.length} recommendations based on your preferences`;
        if (relaxed) {
            message = "Nothing matched every limit exactly, so here are the closest options";
        } else if (recommendations.length === 0) {
            message = "No items matched your request. Try loosening some limits.";
        }

        return res.status(200).json({
            success: true,
            query: req.body.query,
            criteria: req.parsedCriteria,
            explanation: req.parsedCriteria.explanation || null,
            relaxed,
            recommendations,
            count: recommendations.length,
            message,
        });
    } catch (error) {
        console.error("Recommend Food Error:", error);
        return res.status(500).json({
            success: false,
            error: "Failed to get recommendations",
            message: error.message,
        });
    }
};