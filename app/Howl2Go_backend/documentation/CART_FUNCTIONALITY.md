# Shopping Cart with Session Management

This document explains the shopping cart functionality with session management implemented in the Howl2Go backend.

## Overview

The cart system uses **express-session** with MongoDB storage to provide persistent shopping carts for both authenticated and guest users. Sessions are stored in MongoDB and expire after 24 hours (`SESSION_MAX_AGE`). Carts are deleted 7 days after they are created.

The website keeps its own cart in the browser and doesn't call these endpoints. They are used by API clients that talk to the backend directly, such as curl or load tests.

## Features

- **Session-based cart management** - The cart persists across requests through the session cookie
- **Guest cart support** - Users can add items to cart without logging in
- **User cart association** - When users log in, their session cart can be merged with their user cart
- **Automatic cart persistence** - Cart data is stored in MongoDB
- **Cart expiration** - Carts are deleted 7 days after they are created
- **Secure cookies** - HTTPOnly cookies prevent XSS attacks

## Configuration

### Environment Variables

Add these to your `.env` file:

```env
SESSION_SECRET=your_session_secret_key_here_at_least_32_characters_long
SESSION_NAME=howl2go.sid
SESSION_MAX_AGE=86400000  # 24 hours in milliseconds
FRONTEND_URL=http://localhost:3000  # Your frontend URL for CORS
```

### Dependencies

The following packages were installed:

```bash
npm install express-session connect-mongo
```

## API Endpoints

### 1. Get Current Cart

```
GET /api/cart
```

**Authentication:** Optional (works for both authenticated and guest users)

**Response:**
```json
{
  "success": true,
  "data": {
    "cart": {
      "id": "cart_id",
      "items": [
        {
          "foodItem": "food_item_id",
          "restaurant": "McDonald's",
          "item": "Big Mac",
          "calories": 550,
          "totalFat": 30,
          "protein": 25,
          "carbohydrates": 45,
          "price": 5.5,
          "quantity": 2
        }
      ],
      "totalItems": 2,
      "totalPrice": 11,
      "totalCalories": 1100,
      "userId": "user_id_or_null"
    }
  }
}
```

### 2. Add Item to Cart

```
POST /api/cart/items
```

**Authentication:** Optional

**Request Body:**
```json
{
  "foodItemId": "food_item_id",
  "quantity": 2
}
```

**Response:**
```json
{
  "success": true,
  "message": "Item added to cart",
  "data": {
    "cart": { /* cart object */ }
  }
}
```

**Behavior:**
- If item already exists in cart, quantity is increased
- `quantity` is optional and defaults to 1. It must be a whole number of at least 1, sent as a number or a string of digits; anything else (for example 0, 1.5 or "2abc") returns 400 error
- Creates new cart if none exists for the session
- Associates cart with user if authenticated

### 3. Update Item Quantity

```
PATCH /api/cart/items/:foodItemId
```

**Authentication:** Optional

**Request Body:**
```json
{
  "quantity": 5
}
```

**Response:**
```json
{
  "success": true,
  "message": "Cart updated",
  "data": {
    "cart": { /* cart object */ }
  }
}
```

**Behavior:**
- If quantity is 0, item is removed from cart
- If quantity isn't a whole number of 0 or more, sent as a number or a string of digits (for example -1, 1.5 or "2abc"), returns 400 error
- If the item ID is invalid, returns 400 error
- If the item isn't in the cart, returns 404 error

### 4. Remove Item from Cart

```
DELETE /api/cart/items/:foodItemId
```

**Authentication:** Optional

**Response:**
```json
{
  "success": true,
  "message": "Item removed from cart",
  "data": {
    "cart": { /* cart object */ }
  }
}
```

**Behavior:**
- If the item ID is invalid, returns 400 error
- If the item isn't in the cart, returns 404 error

### 5. Clear Cart

```
DELETE /api/cart
```

**Authentication:** Optional

**Response:**
```json
{
  "success": true,
  "message": "Cart cleared",
  "data": {
    "cart": {
      "id": "cart_id",
      "items": [],
      "totalItems": 0,
      "totalPrice": 0,
      "totalCalories": 0
    }
  }
}
```

### 6. Merge Cart on Login

```
POST /api/cart/merge
```

**Authentication:** Required (must be logged in)

**Response:**
```json
{
  "success": true,
  "message": "Cart merged successfully",
  "data": {
    "cart": { /* cart object */ }
  }
}
```

**Behavior:**
- Merges guest cart (session cart) with user's existing cart
- If user has no existing cart, associates session cart with user
- Deletes session cart after merging

## Using the Cart API

The cart is tied to the session cookie (`howl2go.sid`). A client gets it on its first `/api/cart` request and has to send it back on later requests, or each request starts a new session and an empty cart. The website doesn't use these endpoints, and the ingress only routes to the frontend.

Example with curl, keeping the cookie in a cookie jar:

```bash
curl -c jar -b jar http://localhost:4000/api/cart
curl -c jar -b jar -H 'Content-Type: application/json'   -d '{"foodItemId": "<food item id>", "quantity": 2}' http://localhost:4000/api/cart/items
curl -c jar -b jar -X PATCH -H 'Content-Type: application/json'   -d '{"quantity": 3}' http://localhost:4000/api/cart/items/<food item id>
```

To link the cart to a user, send the access token from `POST /api/users/login` (`data.accessToken`) as `Authorization: Bearer <token>`. `POST /api/cart/merge` needs that token and the same session cookie.

## Data Models

### Cart Model

```javascript
{
  sessionId: String,        // Session ID from express-session
  userId: ObjectId,         // User ID (null for guest carts)
  items: [CartItem],        // Array of cart items
  totalItems: Number,       // Total number of items (sum of quantities)
  totalPrice: Number,       // Total price of all items
  expiresAt: Date,          // Expiration date (7 days from creation)
  createdAt: Date,          // Auto-generated by Mongoose
  updatedAt: Date           // Auto-generated by Mongoose
}
```

### Cart Item Structure

```javascript
{
  foodItem: ObjectId,       // Reference to FastFoodItem
  restaurant: String,       // Restaurant/Company name
  item: String,             // Item name
  calories: Number,         // Calories
  totalFat: Number,         // Total fat (g)
  protein: Number,          // Protein (g)
  carbohydrates: Number,    // Carbohydrates (g)
  price: Number,            // Price per item, from its calories (same as search results)
  quantity: Number          // Quantity in cart
}
```

## Session Configuration

The session is configured with the following settings:

- **Where:** only `/api/cart` routes, the only code that reads the session. Other routes don't create sessions or set the cookie
- **Store:** MongoDB (using connect-mongo)
- **Cookie Name:** `howl2go.sid` (configurable via SESSION_NAME)
- **Cookie Max Age:** 24 hours (configurable via SESSION_MAX_AGE)
- **Cookie HTTPOnly:** true (prevents JavaScript access)
- **Cookie Secure:** set when the request came over HTTPS (`secure: 'auto'`). The backend is only reached over plain HTTP inside the cluster, so there the cookie isn't marked Secure. No proxy is trusted, so `X-Forwarded-Proto` doesn't change this
- **Cookie SameSite:** 'lax'
- **Session Resave:** false (don't save unchanged sessions)
- **Session Save Uninitialized:** true (a session is created on the first request, which the cart needs)

## Security Features

1. **HTTPOnly Cookies:** Prevent XSS attacks by making cookies inaccessible to JavaScript
2. **Secure Cookies:** A cookie set over HTTPS is marked Secure, so it is never sent back over plain HTTP
3. **SameSite Cookie Attribute:** Helps prevent CSRF attacks
4. **Session Secret:** Cryptographically signs session cookies
5. **CORS Configuration:** Only allows requests from configured frontend URL
6. **Automatic Expiration:** Carts expire after 7 days to prevent stale data

## Testing

To test the cart functionality:

```bash
npm test src/__tests__/cart.test.js
```

`src/__tests__/session.test.js` covers the session cookie: its flags, keeping one session across requests, and which routes create a session.

## Common Issues and Solutions

### Issue: Cart not persisting across requests

**Solution:** Make sure the client keeps the `howl2go.sid` cookie and sends it back on every request, for example with a cookie jar.

### Issue: Session cookie not being set

**Solution:**
- The cookie is only set on `/api/cart` requests
- For a browser calling the backend directly during local development, check that `FRONTEND_URL` matches the page's origin

### Issue: Cart not merging after login

**Solution:**
- Make sure to call `/api/cart/merge` after successful login
- Ensure the Authorization header with JWT token is included

### Issue: Cart items disappearing

**Solution:**
- Check that cookies are not being blocked by browser settings
- Verify session is not expiring too quickly
- Ensure MongoDB connection is stable

## Future Enhancements

1. **Add pricing data** - Integrate with actual pricing API
2. **Cart sharing** - Allow users to share carts via URL
3. **Save for later** - Move items to a wishlist
4. **Cart analytics** - Track cart abandonment and conversion rates
5. **Promo codes** - Add support for discount codes
6. **Cart notifications** - Notify users of price changes or low stock
