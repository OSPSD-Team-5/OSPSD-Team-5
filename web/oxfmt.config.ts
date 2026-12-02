import { defineConfig } from "oxfmt";

export default defineConfig({
  sortImports: true,
  jsdoc: true,
  sortTailwindcss: true,
  ignorePatterns: ["dist/**", "node_modules/**", "src/api/generated.ts", "openapi.json"],
});
