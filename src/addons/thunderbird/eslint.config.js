const js = require("@eslint/js");
const globals = require("globals");

module.exports = [
  { ignores: ["dist/**", "node_modules/**"] },

  js.configs.recommended,

  // Background script and sign-in pages, bundled by webpack.
  {
    files: ["src/**/*.js"],
    languageOptions: {
      sourceType: "commonjs",
      globals: {
        ...globals.browser,
        ...globals.webextensions,
        // Replaced at build time by webpack's DefinePlugin.
        process: "readonly",
      },
    },
  },

  // Privileged Experiment script, loaded by Thunderbird into its own scope.
  {
    files: ["experiments/**/*.js"],
    languageOptions: {
      sourceType: "script",
      globals: {
        ChromeUtils: "readonly",
        ExtensionAPIPersistent: "readonly",
        ExtensionCommon: "readonly",
        Services: "readonly",
        console: "readonly",
      },
    },
  },

  // Build configuration and tests, run by Node.
  {
    files: ["*.js", "*.cjs", "scripts/**/*.js", "tests/**/*.js"],
    languageOptions: {
      sourceType: "commonjs",
      globals: globals.node,
    },
  },
];
