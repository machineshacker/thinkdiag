/// <reference types="vitest/config" />
import { defineConfig } from "vite";

export default defineConfig({
  // Relative asset paths so dist/ works from any static host or subfolder
  // (e.g. GitHub Pages under /<repo>/).
  base: "./",
  test: {
    include: ["src/**/*.test.ts", "test/**/*.test.ts"],
  },
});
