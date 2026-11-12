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

export const getReadiness = (req, res) => {
  if (mongoose.connection.readyState === 1) {
    return res.json({ status: 'ready' });
  }

  res.status(503).json({ status: 'not_ready', reason: 'mongodb_not_connected' });
};
