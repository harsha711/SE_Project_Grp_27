// Types for what jest.setup.js adds at run time, so `next build`, which type-checks the tests, accepts them.
import "@testing-library/jest-dom";

declare global {
  var mockRouterPush: jest.Mock;
  var mockRouterReplace: jest.Mock;
}
