import { defineConfig } from "oxlint";

export default defineConfig({
  plugins: ["typescript", "react", "jsx-a11y", "vitest", "import", "promise"],
  categories: {
    correctness: "error",
    perf: "warn",
    suspicious: "warn",
  },
  rules: {
    "react/react-in-jsx-scope": "off",
    "react/jsx-no-constructed-context-values": "off",
    "import/no-unassigned-import": [
      "warn",
      { allow: ["**/*.css", "@testing-library/jest-dom/vitest"] },
    ],
    "typescript/no-misused-promises": "error",
  },
  ignorePatterns: ["dist/**", "node_modules/**", "src/api/generated.ts", "openapi.json"],
});
