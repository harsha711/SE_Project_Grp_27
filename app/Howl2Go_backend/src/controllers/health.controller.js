import mongoose from 'mongoose';
import config from '../config/env.js';

export const getHealthStatus = (req, res) => {
  res.json({
    status: 'ok',
    service: 'food-delivery-backend',
    version: config.appVersion,
    uptime: process.uptime(),
    timestamp: new Date().toISOString(),
  });
};

export const getLiveness = (req, res) => {
  res.json({ status: 'ok' });
};

// Under the probe's 1 s timeout, so a hung ping fails the check instead of the probe
const STORE_PING_TIMEOUT_MS = 500;

const pingSessionStore = async (store) => {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('session store ping timed out')), STORE_PING_TIMEOUT_MS);
  });
  try {
    // clientP rejects if the store never connected and stays pending while it is still connecting
    await Promise.race([store.clientP.then((client) => client.db().admin().ping()), timeout]);
  } finally {
    clearTimeout(timer);
  }
};

export const getReadiness = async (req, res) => {
  if (mongoose.connection.readyState !== 1) {
    return res.status(503).json({ status: 'not_ready', reason: 'mongodb_not_connected' });
  }

  try {
    await pingSessionStore(req.app.locals.sessionStore);
  } catch {
    return res.status(503).json({ status: 'not_ready', reason: 'session_store_unavailable' });
  }

  res.json({ status: 'ready' });
};
