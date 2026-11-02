/**
 * Item pricing. The dataset has no real prices, so price is derived from
 * calories: ~$0.01 per calorie, min $2.00, max $15.00.
 */
export const PRICE_PER_CALORIE = 0.01;
export const MIN_PRICE = 2.0;
export const MAX_PRICE = 15.0;

/**
 * Calculate price based on calories
 * @param {number} calories - Calorie count
 * @returns {number} - Calculated price
 */
export const calculatePrice = (calories) => {
  if (!calories || calories <= 0) return MIN_PRICE;
  const basePrice = calories * PRICE_PER_CALORIE;
  return Math.min(Math.max(basePrice, MIN_PRICE), MAX_PRICE);
};

/**
 * Convert a price constraint into the equivalent calorie constraint
 * @param {{min?: number, max?: number}} price - Price range in dollars
 * @returns {{min?: number, max?: number} | null} - Calorie range, {} when the
 *   price range allows every item, or null when it allows none
 */
export const priceToCalorieRange = ({ min, max } = {}) => {
  if (max !== undefined && max < MIN_PRICE) return null;
  if (min !== undefined && min > MAX_PRICE) return null;

  const range = {};
  if (min !== undefined && min > MIN_PRICE) {
    range.min = Math.ceil(min / PRICE_PER_CALORIE);
  }
  if (max !== undefined && max < MAX_PRICE) {
    range.max = Math.floor(max / PRICE_PER_CALORIE);
  }
  return range;
};
