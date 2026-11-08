import js from '@eslint/js';
import globals from 'globals';

export default [
    { ignores: ['node_modules/**', 'coverage/**'] },
    js.configs.recommended,
    {
        languageOptions: { globals: globals.node },
        rules: {
            // Express error handlers need the unused `next` arg in their signature
            'no-unused-vars': ['error', { argsIgnorePattern: '^_|^next$' }],
        },
    },
    {
        files: ['src/__tests__/**'],
        languageOptions: { globals: globals.jest },
    },
];
