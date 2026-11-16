import dotenv from 'dotenv';

dotenv.config();

const rawPort = process.env.PORT ?? '4000';
const parsedPort = Number.parseInt(rawPort, 10);

export const config = {
  nodeEnv: process.env.NODE_ENV || 'development',
  appVersion: process.env.APP_VERSION || 'dev',
  port: Number.isNaN(parsedPort) ? 4000 : parsedPort,
  mongodbUri: process.env.MONGODB_URI,
  session: {
    secret: process.env.SESSION_SECRET || 'your-secret-key-change-this-in-production',
    name: process.env.SESSION_NAME || 'howl2go.sid',
    maxAge: Number.parseInt(process.env.SESSION_MAX_AGE || '86400000', 10), // 24 hours default
  },
  groq: {
    apiKey: process.env.GROQ_API_KEY,
  },
  // Test-only faults for release checks, read by middleware/fault.middleware.js
  fault: {
    errorRate: process.env.FAULT_ERROR_RATE,
    latencyMs: process.env.FAULT_LATENCY_MS,
    delayStartS: process.env.FAULT_DELAY_START_S,
  },
};

// Without these a production server would sign sessions with the fallback above, which is public in this repo,
// fail every login, or sign refresh tokens with the access token key
const PRODUCTION_SECRETS = ['JWT_SECRET', 'JWT_REFRESH_SECRET', 'SESSION_SECRET'];

/**
 * Names the signing secrets a production server is missing; other environments keep their fallbacks.
 * @param {NodeJS.ProcessEnv} environment
 * @returns {string[]} Missing or blank secret names
 */
export const missingProductionSecrets = (environment = process.env) =>
  environment.NODE_ENV === 'production'
    ? PRODUCTION_SECRETS.filter((key) => !environment[key]?.trim())
    : [];

/**
 * Get environment variable with optional default value
 * @param {string} key - Environment variable key
 * @param {string} defaultValue - Default value if not found
 * @returns {string} Environment variable value
 */
export const getEnvVariable = (key, defaultValue = '') => {
  return process.env[key] || defaultValue;
};

export default config;
