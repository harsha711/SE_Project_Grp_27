import cors from 'cors';
import express from 'express';
import morgan from 'morgan';
import session from 'express-session';
import MongoStore from 'connect-mongo';
import mongoose from 'mongoose';
import env from './config/env.js';
import routes from './routes/index.js';
import healthRouter from './routes/health.routes.js';
import { register } from './config/metrics.js';
import { recordRequestDuration } from './middleware/metrics.middleware.js';
import { createFaultInjection } from './middleware/fault.middleware.js';

const app = express();

// Global middleware
app.use(cors({
  origin: process.env.FRONTEND_URL || 'http://localhost:3000',
  credentials: true, // Allow cookies to be sent
}));
app.use(express.json());
app.use(express.urlencoded({ extended: true }));
// Express 5 leaves req.body undefined when a request has no body
app.use((req, res, next) => {
  req.body ??= {};
  next();
});
app.use(morgan(env.nodeEnv === 'production' ? 'combined' : 'dev'));

// Probes must not create sessions or depend on the session store
app.use('/api/health', healthRouter);

// Same for Prometheus scrapes
app.get('/metrics', async (req, res) => {
  res.set('Content-Type', register.contentType);
  res.send(await register.metrics());
});

// Below health and /metrics so the numbers only reflect real user traffic
app.use(recordRequestDuration);

// Test-only faults, off unless FAULT_* is set. After the metrics so they are recorded,
// before the routes so an injected 500 is still recorded under the route it hit.
const faultInjection = createFaultInjection(env.fault);
if (faultInjection) {
  app.use('/api', faultInjection);
}

// Exported so tests can close its database connection
// Our own client, so readiness can ping it without reading connect-mongo's private fields
const sessionClientPromise = new mongoose.mongo.MongoClient(env.mongodbUri).connect();
export const sessionStore = MongoStore.create({
  clientPromise: sessionClientPromise,
  touchAfter: 24 * 3600, // lazy session update (in seconds)
  crypto: {
    secret: env.session.secret
  }
});
// Separate from mongoose's connection, so readiness checks it too
app.locals.sessionClientPromise = sessionClientPromise;

// Only the cart reads the session. Elsewhere a session would just be an unused document per request,
// for example on every login the frontend makes from its server.
app.use('/api/cart', session({
  secret: env.session.secret,
  name: env.session.name,
  resave: false,
  saveUninitialized: true, // Create session even if not modified (needed for cart)
  store: sessionStore,
  cookie: {
    maxAge: env.session.maxAge,
    httpOnly: true,
    // Secure only when the request itself came over HTTPS. Over plain HTTP the cookie has already
    // crossed the network unencrypted, and a Secure cookie would just never be sent back.
    // No proxy is trusted, so X-Forwarded-Proto is ignored. A proxy that ends HTTPS in front of the
    // backend would have to be trusted with app.set('trust proxy') before this marks cookies Secure.
    secure: 'auto',
    // In-cluster clients and the frontend's server call the backend directly, never cross-site
    sameSite: 'lax',
  }
}));

// API routes
app.use('/api', routes);

// Health check fallback for root requests
app.get('/', (req, res) => {
  res.json({
    status: 'ok',
    message: 'Food Delivery API is running',
  });
});

// 404 handler. The mark makes the request count as unmatched in the metrics, also when a route called next().
app.use((req, res) => {
  res.locals.unmatched = true;
  res.status(404).json({
    message: 'Resource not found',
  });
});

// Centralized error handler
app.use((err, req, res, next) => {
  console.error(err);
  res.status(err.status || 500).json({
    message: err.message || 'Internal server error',
  });
});

export default app;
