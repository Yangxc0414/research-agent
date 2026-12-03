import { defineConfig } from "@playwright/test";

// Isolated, route-mocked frontend tests: no backend or existing user service is started/stopped.
export default defineConfig({
  testDir: ".",
  testMatch: "full-chain.spec.ts",
  grep: /dual-source research frame/,
  timeout: 45_000,
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  outputDir: "../test-results/research-frame",
  use: {
    baseURL: "http://127.0.0.1:5197",
    headless: true,
    viewport: { width: 1440, height: 1000 },
    channel: "msedge"
  },
  webServer: {
    command: "npm run dev -- --port 5197 --strictPort",
    cwd: "..",
    url: "http://127.0.0.1:5197",
    reuseExistingServer: false,
    timeout: 120_000
  }
});
