# Howl2Go API Documentation

**Quick, practical guide to the Howl2Go REST API**

---

## Base URL

```
Development: http://localhost:4000/api
Production:  Coming Soon
```

---

## Quick Start

```bash
curl -X POST http://localhost:4000/api/food/recommend \
  -H "Content-Type: application/json" \
  -d '{"query": "I just finished a workout", "limit": 10}'
```

---

## Endpoints

### 1. Health Check

**`GET /api/health`**

Check if the API is running and which version it is. `version` comes from `APP_VERSION` and defaults to `dev`.

**Response:**
```json
{
  "status": "ok",
  "service": "food-delivery-backend",
  "version": "dev",
  "uptime": 3600.45,
  "timestamp": "2026-11-04T20:00:00.000Z"
}
```

**`GET /api/health/live`**

Liveness check for Kubernetes startup and liveness probes. Returns 200 while the process is running and does not check any dependencies.

**Response:**
```json
{
  "status": "ok"
}
```

**`GET /api/health/ready`**

Readiness check for Kubernetes readiness probes. Returns 200 when the app's MongoDB connection is up and the session store answers a ping within 500 ms, and 503 otherwise. Groq is not checked.

**Response (200):**
```json
{
  "status": "ready"
}
```

**Response (503):**
```json
{
  "status": "not_ready",
  "reason": "mongodb_not_connected"
}
```

`reason` is `mongodb_not_connected` when the app's MongoDB connection is down, or `session_store_unavailable` when the session store's own connection doesn't answer.

These endpoints do not create a session.

---

### 2. Get Recommendations

**`POST /api/food/recommend`**

Turns a natural language request, including vague ones like "something light" or "comfort food", into search criteria with the LLM, then returns matching menu items ranked by what the request cares about most.

**Request:**
```json
{
  "query": "healthy lunch",
  "limit": 10
}
```

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| query | string | Yes | - | Natural language request |
| limit | number | No | 30 | Maximum number of recommendations (1-100) |

**Response:**
```json
{
  "success": true,
  "query": "healthy lunch",
  "criteria": {
    "calories": { "max": 600 },
    "saturatedFat": { "max": 8 },
    "sodium": { "max": 1200 },
    "excludeCategories": ["breakfast", "dessert", "side"],
    "excludeTags": ["fried"],
    "sortBy": "protein_per_calorie_desc",
    "explanation": "Lighter, non-fried meals with good protein for the calories."
  },
  "explanation": "Lighter, non-fried meals with good protein for the calories.",
  "relaxed": false,
  "recommendations": [
    {
      "_id": "68f4463b5437a8dff9c91530",
      "company": "KFC",
      "item": "KENTUCKY GRILLED CHICKEN Breast",
      "category": "chicken",
      "tags": ["grilled"],
      "calories": 210,
      "protein": 38,
      "price": 2.1
    }
  ],
  "count": 10,
  "message": "Here are 10 recommendations based on your preferences"
}
```

How results are chosen:
- Drinks and condiments are left out unless the request asks for a category or a specific item.
- Results are ranked by `criteria.sortBy` (for example `protein_desc`, `protein_per_calorie_desc`, `calories_asc`, `price_asc`), duplicates are removed, and the list is cut to `limit`.
- If nothing meets every numeric limit, the limits are dropped, the closest options are returned and `relaxed` is `true`.
- Requests unrelated to food return `400` with `error: "No nutritional criteria found"`.

---

## Search Criteria

The LLM output is validated against this schema; anything else is dropped (`src/utils/searchCriteria.js`).

| Field | Shape | Example request |
|-------|-------|-----------------|
| `calories`, `protein`, `totalFat`, `saturatedFat`, `transFat`, `carbs`, `fiber`, `sugars` | `{ "min", "max" }` (kcal / g) | "at least 30g of protein" |
| `sodium`, `cholesterol` | `{ "min", "max" }` (mg) | "low sodium" |
| `price` | `{ "min", "max" }` (USD) | "under $8" |
| `item` | `{ "name" }` | "Big Mac", "nuggets" |
| `company` | `{ "name" }` | "from Wendy's" |
| `categories`, `excludeCategories` | burger, chicken, pizza, mexican, sandwich, salad, breakfast, side, dessert, drink, condiment, entree | "dessert", "lunch" |
| `tags`, `excludeTags` | spicy, vegetarian, fried, grilled | "spicy", "not fried" |
| `sortBy` | see above | "most protein" |
| `explanation` | string | shown to the user |

Categories and tags are derived from item names by `src/utils/foodClassifier.js`. Tags are best-effort hints, not dietary guarantees.

---

## Query Examples

### Goals and Moods
```
"I just finished a workout"     → protein ≥ 25g, most protein first
"I'm on a diet"                 → ≤ 500 calories, best protein per calorie
"I'm really hungry"             → ≥ 700 calories
"comfort food"                  → burgers, chicken, pizza
"something sweet"               → desserts
```

### Specific Numbers
```
"at least 30g of protein"
"less than 500 calories"
"a burger between $5 and $8"
```

### Combined
```
"vegetarian breakfast under $4"
"spicy chicken from KFC"
"McDonald's burger under 500 calories"
```

---

## Nutritional Fields

| Field | Database Field | Unit | Example |
|-------|----------------|------|---------|
| Calories | `calories` | kcal | "under 500 calories" |
| Protein | `protein` | g | "at least 30g of protein" |
| Fat | `totalFat` | g | "low fat" |
| Carbs | `carbs` | g | "low carb" |
| Fiber | `fiber` | g | "high fiber" |
| Sugar | `sugars` | g | "low sugar" |
| Sodium | `sodium` | mg | "low sodium" |
| Cholesterol | `cholesterol` | mg | "low cholesterol" |
| Saturated Fat | `saturatedFat` | g | "low saturated fat" |
| Trans Fat | `transFat` | g | "no trans fat" |

Price is not in the dataset; it is derived from calories ($0.01 per calorie, $2 to $15, see `src/utils/pricing.js`).

---

## Error Handling

### Error Response Format
```json
{
  "success": false,
  "error": "error_type",
  "message": "Human-readable error description"
}
```

### Common Errors

**400 - Missing Query**
```json
{
  "success": false,
  "error": "Query parameter is required",
  "message": "Please provide a food query"
}
```

**200 - No Results**
```json
{
  "success": true,
  "relaxed": false,
  "recommendations": [],
  "count": 0,
  "message": "No items matched your request. Try loosening some limits."
}
```

**500 - LLM Service Error**
```json
{
  "success": false,
  "error": "Failed to parse query",
  "message": "AI service temporarily unavailable"
}
```

**Fixes:**
- Missing Query: Include `query` field in request body
- No Results: Make criteria less restrictive
- LLM Error: Check `GROQ_API_KEY` in backend `.env`, wait 60s and retry

---

## Code Examples

### JavaScript (Fetch)

```javascript
async function searchFood(query, limit = 10) {
  const response = await fetch('http://localhost:4000/api/food/recommend', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit })
  });

  const data = await response.json();

  if (!data.success) {
    throw new Error(data.message);
  }

  return data.recommendations;
}

// Usage
const results = await searchFood("high protein meal");
console.log(results);
```

### TypeScript

```typescript
interface FoodItem {
  _id: string;
  company: string;
  item: string;
  category: string;
  tags: string[];
  calories: number | null;
  protein: number | null;
  totalFat: number | null;
  carbs: number | null;
  price: number;
}

interface RecommendResponse {
  success: boolean;
  explanation: string | null;
  relaxed: boolean;
  recommendations: FoodItem[];
  count: number;
  message: string;
}

async function searchFood(query: string): Promise<FoodItem[]> {
  const response = await fetch('http://localhost:4000/api/food/recommend', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit: 10 })
  });

  const data: RecommendResponse = await response.json();
  return data.recommendations;
}
```

### Python

```python
import requests

def search_food(query, limit=10):
    response = requests.post(
        'http://localhost:4000/api/food/recommend',
        json={'query': query, 'limit': limit}
    )
    data = response.json()

    if data['success']:
        return data['recommendations']
    else:
        raise Exception(data['message'])

# Usage
results = search_food("high protein meal")
for item in results:
    print(f"{item['item']}: {item['protein']}g protein")
```

### React Hook

```typescript
import { useState, useCallback } from 'react';

export function useFoodSearch() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const searchFood = useCallback(async (query: string, limit = 10) => {
    setLoading(true);
    setError(null);

    try {
      const response = await fetch('http://localhost:4000/api/food/recommend', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, limit })
      });

      const data = await response.json();

      if (!data.success) {
        throw new Error(data.message);
      }

      return data;
    } catch (err) {
      setError(err.message);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  return { searchFood, loading, error };
}
```

---

## Best Practices

### Query Optimization
- ✅ Use specific numbers: "at least 30g of protein"
- ✅ Combine criteria: "high protein, low carb, under 500 cal"
- ✅ Test with `/parse` endpoint first
- ❌ Avoid generic queries: "food"
- ❌ Don't send queries on every keystroke (use debouncing)

### Error Handling
```javascript
try {
  const data = await searchFood(query);
  if (!data.success) {
    showUserMessage(data.message);
    return;
  }
  // Process results
} catch (error) {
  showUserMessage('Unable to connect. Please try again.');
}
```

### Performance
- Debounce search inputs (300-500ms)
- Cache common queries
- Use pagination (limit 10-20)
- Show loading states

---

## Rate Limits

**Groq API (Free Tier):**
- 30 requests per minute
- 14,400 requests per day
- ~500ms-2s response time

**Recommendations:**
- Debounce search inputs
- Cache results client-side
- Avoid unnecessary parse requests

---

## Troubleshooting

### "GROQ_API_KEY is not set"
```bash
# Check .env file
cat "app/Howl2Go_backend/.env"

# Should contain:
GROQ_API_KEY=your_actual_key_here

# Restart server
npm run dev
```

### CORS Errors
Verify CORS is enabled in `src/app.js`:
```javascript
app.use(cors());
```

### Slow Response Times
- Use pagination (limit 10-20)
- Implement caching
- Add loading indicators
- Use `/recommend` instead of `/search` for faster results

### No Results Found
1. Test with `/parse` to see how query is interpreted
2. Make criteria less restrictive
3. Check database has matching items

### MongoDB Connection Failed
```bash
# Check connection string in .env
MONGODB_URI=mongodb://localhost:27017/food_delivery

# Verify MongoDB is running
mongosh
```

---

## Support

- **GitHub**: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO
- **Email**: support_howl2go@gmail.com
- **Issues**: https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO/issues

---

**API Version:** 1.0.0
**Last Updated:** January 2025
**Project:** Howl2Go - CSC-519-Project-HOWL2GO
