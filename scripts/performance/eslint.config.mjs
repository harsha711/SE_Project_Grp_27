import { createRequire } from 'node:module';

// Reuse the repository's existing ESLint installation; no new package is needed.
const require = createRequire(new URL('../../app/Howl2Go_backend/package.json', import.meta.url));
const js = require('@eslint/js');
const globals = require('globals');

export default [
  js.configs.recommended,
  { languageOptions: { globals: globals.node },
    rules: { 'no-unused-vars': ['error', { varsIgnorePattern: '^_', argsIgnorePattern: '^_' }] } },
];
