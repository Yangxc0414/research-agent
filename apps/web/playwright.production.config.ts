import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  testMatch: "production-smoke.spec.ts",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:4175",
    headless: true,
    viewport: { width: 1440, height: 1000 },
    channel: "msedge"
  },
  webServer: [
    {
      command: "npm run build && npx vite preview --host 127.0.0.1 --port 4175 --strictPort",
      url: "http://127.0.0.1:4175",
      reuseExistingServer: false,
      timeout: 120_000,
      env: { ...process.env, RUNTIME_PROXY_URL: "http://127.0.0.1:8792" }
    },
    {
      command: "python -m research_agent.runtime --host 127.0.0.1 --port 8792 --jobs-root runtime_data/web-jobs-production-ui",
      cwd: "../..",
      url: "http://127.0.0.1:8792/api/health",
      reuseExistingServer: false,
      timeout: 120_000,
      env: { ...process.env, PYTHONUTF8: "1" }
    }
  ]
});
