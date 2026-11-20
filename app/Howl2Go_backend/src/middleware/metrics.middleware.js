import { httpRequestDuration } from '../config/metrics.js';

const routeLabel = (baseUrl, path) => {
  const route = `${baseUrl}${path}`;
  return route.length > 1 ? route.replace(/\/$/, '') : route;
};

export const recordRequestDuration = (req, res, next) => {
  const stopTimer = httpRequestDuration.startTimer();

  // The label is taken when the router matches a route, while req.baseUrl still names that route's router. Once the
  // request leaves the router, for example on its way to the error handler, Express resets req.baseUrl but keeps
  // req.route, which would drop the /api/... prefix that the SLI recording rules select on.
  let label = 'unmatched';
  let route;
  Object.defineProperty(req, 'route', {
    configurable: true,
    enumerable: true,
    get: () => route,
    set: (value) => {
      route = value;
      if (value) {
        label = routeLabel(req.baseUrl, value.path);
      }
    },
  });

  res.on('finish', () => {
    stopTimer({
      method: req.method,
      // app.js's 404 handler marks the requests no route answered, also when a route passed them on with next()
      route: res.locals.unmatched ? 'unmatched' : label,
      status_code: res.statusCode,
    });
  });

  next();
};
