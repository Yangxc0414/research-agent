import { defineConfig } from "@playwright/test";

// Isolated frontend-only verification. All research/broker execution is explicitly route-mocked.
// Never starts/stops an existing runtime or the user's 5173/5175/8789 services.
export default defineConfig({
  testDir: ".",
  testMatch: ["research-flow.spec.ts", "command-palette.spec.ts", "local-broker.spec.ts", "workbench-accessibility.spec.ts", "context-actions.spec.ts"],
  timeout: 45_000,
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  outputDir: "../test-results/research-flow",
  use: { baseURL: "http://127.0.0.1:5198", headless: true, viewport: { width: 1440, height: 1000 }, channel: "msedge" },
  webServer: {
    command: "npm run dev -- --port 5198 --strictPort", cwd: "..",
    url: "http://127.0.0.1:5198", reuseExistingServer: false, timeout: 120_000,
    env: { ...process.env, RUNTIME_PROXY_URL: "http://127.0.0.1:18998" }
  }
});
