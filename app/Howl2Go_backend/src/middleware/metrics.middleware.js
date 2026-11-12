import { httpRequestDuration } from '../config/metrics.js';

const getRouteLabel = (req) => {
  if (!req.route) {
    return 'unmatched';
  }

  const route = `${req.baseUrl}${req.route.path}`;
  return route.length > 1 ? route.replace(/\/$/, '') : route;
};

export const recordRequestDuration = (req, res, next) => {
  const stopTimer = httpRequestDuration.startTimer();

  res.on('finish', () => {
    stopTimer({
      method: req.method,
      route: getRouteLabel(req),
      status_code: res.statusCode,
    });
  });

  next();
};
