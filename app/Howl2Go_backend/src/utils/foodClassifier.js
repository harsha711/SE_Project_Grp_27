/**
 * Rule-based classification of menu items by name. The dataset only has
 * nutrition columns, so category and tags are derived here and stored on
 * each FastFoodItem (see scripts/importFastFoodData.js and
 * scripts/enrichFastFoodData.js). Tags are best-effort hints, not dietary
 * guarantees.
 */

export const CATEGORIES = [
    "burger",
    "chicken",
    "pizza",
    "mexican",
    "sandwich",
    "salad",
    "breakfast",
    "side",
    "dessert",
    "drink",
    "condiment",
    "entree",
];

export const TAGS = ["spicy", "vegetarian", "fried", "grilled"];

// Categories that are not a meal on their own; search leaves them out unless asked
export const NON_MEAL_CATEGORIES = ["drink", "condiment"];

// Rules are checked in order; the first match wins
const CATEGORY_RULES = [
    ["side", /apple (dippers|bites|slices)|fruit cup|chips and nacho|baked potato/],
    [
        "condiment",
        /\b(sauce|(?<!no |w\/o )dressing|vinaigrette|packet|(?<!vanilla )syrup|sweetener|mayonnaise|ketchup|jelly|jam|preserves|margarine|croutons|creamer|coffee cream|spread|salsa|guacamole|sour cream|dip)\b|^honey$|peanuts \(for sundaes\)|cheese \(slice\)|^(american|cheddar|swiss) cheese/,
    ],
    [
        "dessert",
        /shake|frosty|mcflurry|sundae|\bcone\b|(?<!pot )\bpie\b|cookie|(?<!pan|hot)cake|brownie|cinnabon|cinnamon|turnover|ice cream|soft serve|delights|parfait|blizzard|churro|apple ?sauce/,
    ],
    [
        "drink",
        /fl oz|\b\d+ ?oz\b|coffee|\blatte\b|cappuccino|mocha|espresso|\btea\b|lemonade|limeade|juice|coke|coca|cola|pepsi|sprite|dew|dr\.? pepper|fanta|root beer|water|\bmilk\b|smoothie|frappe|freeze|powerade|hi-c|mist|7 ?up|beverage|punch|\bg2\b|lifewater|hot chocolate|manzanita|miranda|tropicana|\bsoda\b/,
    ],
    [
        "breakfast",
        /breakfast|mcgriddle|mcmuffin|croissan|hotcake|pancake|hash ?brown|oatmeal|bagel|\begg\b|skillet|platter|french toast|english muffin|sausage bowl|sausage burrito|biscuit/,
    ],
    ["pizza", /pizza|\bslices?\b/],
    ["salad", /^(?!.*(potato|macaroni) salad).*salad/],
    [
        "mexican",
        /taco|burrito|quesadilla|chalupa|gordita|crunchwrap|nacho|quesarito|chimichanga|enchirito|power menu bowl|roll up|mexican/,
    ],
    [
        "burger",
        /burger|whopper|big mac|quarter pounder|baconator(?! fries)|dave['’]s|stacker|\bangus\b|big n['’] tasty|\bking sandwich|bacon king|\bmcdouble\b|double stack|mac snack wrap/,
    ],
    [
        "chicken",
        /chicken|nugget|tender|\bwings?\b|drumstick|thigh|breast|mcchicken|popcorn|strips|colonel|pot pie|famous bowl|snack wrap|twister|honey bbq sandwich|asiago ranch club|gizzard|liver/,
    ],
    ["sandwich", /sandwich|wrap|jamwich|mcrib|\bclub\b|\bsub\b|fish|filet|\bmelt\b/],
    [
        "side",
        /fries|onion rings|potato|coleslaw|\bslaw\b|corn|mac(aroni)? (&|and) cheese|beans|rice|macaroni salad|apple slices|cornbread|chips|\bside\b|mozzarella sticks/,
    ],
];

const SPICY = /spicy|jalape|buffalo|habanero|chipotle|diablo|fiery|\bfire\b|ghost pepper|nashville|hot sauce|hot mustard|kickin|cayenne|sriracha/;
const FRIED = /crispy|fried|nugget|tender|popcorn|extra crispy|original recipe|fries|onion rings|hash ?brown|chicken littles|strips|selects|chalupa|doritos|hush|homestyle|mcchicken|original chicken|classic chicken|spicy chicken (sandwich|wrap)|spicy asiago|southern style|chicken biscuit|gizzard|liver|fish|^(chicken )?(breast|drumstick|thigh|whole wing)$/;
const GRILLED = /grilled/;

const MEAT = /beef|chicken|bacon|sausage|\bham\b|steak|pork|pepperoni|meat|turkey|fish|filet|shrimp|whopper|burger|big mac|quarter pounder|baconator|dave['’]s|stacker|angus|mcchicken|mcmuffin|mcgriddle|mcrib|nugget|tender|\bwings?\b|drumstick|thigh|breast|pot pie|famous bowl|club|carnitas|chorizo|patty|big breakfast|fully loaded|egg-normous|biggie|breakfast burrito(?!.*\(v\))|mcdouble|colonel['’]s sandwich|taco salad|supremo|snack wrap|twister|gizzard|liver|mcrib|double stack|honey bbq sandwich|supreme|hawaiian|chili|gravy|big n['’] tasty|king sandwich|bacon king|bowl|platter|green beans|baked beans/;
const VEGGIE = /impossible|beyond meat|veggie|\(v\)|black bean|\bbean\b|garden side|cheese quesadilla|cheesy roll up|nacho fries(?! bellgrande)|chips and nacho/;
const NON_FOOD = new Set(["drink", "condiment"]);

// McDonald's US fries and hash browns contain natural beef flavor
const MCDONALDS_NOT_VEGETARIAN = /fries|hash brown/;

/**
 * Classify a menu item by its name
 * @param {string} item - Item name, e.g. "Spicy Crispy Chicken Jr."
 * @param {string} [company] - Restaurant, for restaurant-specific recipes
 * @returns {{category: string, tags: string[]}}
 */
export const classifyItem = (item, company = "") => {
    // nosemgrep: regex_dos -- /\s+/ is linear and every pattern here is a constant, not user input
    const name = String(item || "")
        .toLowerCase()
        .replace(/\s+/g, " ");

    const match = CATEGORY_RULES.find(([, pattern]) => pattern.test(name));
    const category = match ? match[0] : "entree";

    const tags = [];
    if (SPICY.test(name)) tags.push("spicy");
    if (!NON_FOOD.has(category)) {
        // Taco Bell items default to beef, so Mexican dishes need an explicit marker
        const withoutRemovedMeat = name.replace(/without chicken/g, "");
        const vegetarian =
            !(/mcdonald/i.test(company) && MCDONALDS_NOT_VEGETARIAN.test(name)) &&
            (VEGGIE.test(name) ||
                (category !== "mexican" && !MEAT.test(withoutRemovedMeat)));
        if (vegetarian) tags.push("vegetarian");
        if (FRIED.test(name)) tags.push("fried");
        if (GRILLED.test(name)) tags.push("grilled");
    }

    return { category, tags };
};
