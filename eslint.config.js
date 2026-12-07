import js from "@eslint/js"; // ESLint's recommended rule set
import globals from "globals"; // Lists of global names for Node.js and browsers

// Covers the ingestion package (Node.js) and the dashboard scripts (browser).
// packages/reddit-devvit is TypeScript and is checked by its own "typecheck".
export default [ // Flat config: a list of config objects applied in order
  // Skip installed packages, the Python venv and the TypeScript app
  { ignores: ["**/node_modules/", ".venv/", "packages/reddit-devvit/"] },
  js.configs.recommended, // Start from the recommended rules
  { // Extra rules for every file
    rules: { // Rule name to severity
      complexity: ["warn", 10], // Warn when a function has more than 10 paths
      eqeqeq: "error", // Require === and !== instead of == and !=
      "no-shadow": "warn", // Warn when an inner name hides an outer one
      "no-var": "error", // Use let or const, never var
      "prefer-const": "error", // Use const when a variable is never reassigned
    }, // End of the rules
  }, // End of the shared block
  { // Settings for the ingestion package
    files: ["packages/ingestion/**/*.js"], // Every JS file in the package
    languageOptions: { globals: globals.node }, // Node.js globals such as process
  }, // End of the Node.js block
  { // Settings for the dashboard scripts
    files: ["static/**/*.js"], // Scripts served to the browser
    languageOptions: { // How those files are parsed
      sourceType: "script", // Plain scripts, not ES modules
      // Browser globals plus Chart.js (Chart) and Leaflet (L)
      globals: { ...globals.browser, Chart: "readonly", L: "readonly" },
    }, // End of the language options
  }, // End of the browser block
]; // End of the config list
