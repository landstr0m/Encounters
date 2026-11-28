// ESLint for the Encounters app (Tests workflow: npx eslint). Only checks that catch dead or wrong code, no style rules:
// Prettier does the formatting. The parts in js/ share one global scope, so unused / undefined globals are checked by
// tools/code_index.py instead (ESLint sees one file at a time).
export default [
  {
    files: ["js/*.js", "statuses.js", "sw.js"],
    languageOptions: { ecmaVersion: 2020, sourceType: "script" },
    rules: {
      "no-unused-vars": ["error", { vars: "local", args: "after-used", caughtErrors: "none" }],
      "no-unreachable": "error",
      "no-dupe-keys": "error",
      "no-duplicate-case": "error",
      "no-dupe-else-if": "error",
      "no-self-assign": "error",
      "no-empty": "error", // an empty block needs a comment saying why (e.g. a catch that may fail on purpose)
      "no-redeclare": "off", // on again once BUGS.md R12 (events.js handlers split) is done
    },
  },
];
