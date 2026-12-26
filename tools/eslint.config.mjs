// Used by tools/lint-ui.sh with kppmods' ESLint. A name that is not defined, JSX components included, compiles but crashes
// the extension when it loads.
const names = ['clearInterval', 'clearTimeout', 'console', 'fetch', 'setInterval', 'setTimeout'];
export default [{
  files: ['**/*.{js,jsx,mjs}'],
  languageOptions: {
    ecmaVersion: 'latest', sourceType: 'module', parserOptions: { ecmaFeatures: { jsx: true } },
    globals: Object.fromEntries(names.map((n) => [n, 'readonly'])),
  },
  rules: { 'no-undef': 'error', 'no-unused-vars': ['error', { ignoreRestSiblings: true, args: 'none', caughtErrors: 'none' }] },
}];
