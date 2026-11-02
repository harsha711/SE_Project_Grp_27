/**
 * Global setup for Jest tests
 * This file runs once before all test suites
 */
import { MongoMemoryServer } from 'mongodb-memory-server';

export default async function globalSetup() {
  // Set test environment variables if needed
  process.env.NODE_ENV = 'test';

  // In CI, run against a throwaway in-memory MongoDB instead of Atlas
  if (process.env.USE_MEMORY_DB === 'true') {
    const mongod = await MongoMemoryServer.create();
    globalThis.__MONGOD__ = mongod;
    process.env.MONGODB_URI = mongod.getUri('howl2go-test');
    console.log(`Using in-memory MongoDB: ${process.env.MONGODB_URI}`);
  }

  console.log('Global test setup complete');
}
