import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  testMatch: "static-demo.spec.ts",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:4173",
    headless: true,
    viewport: { width: 1440, height: 1000 },
    channel: "msedge"
  },
  webServer: [
    {
      command: "npm run build:site && npx vite preview --mode static --outDir ../../site/app --host 127.0.0.1 --port 4173 --strictPort",
      url: "http://127.0.0.1:4173",
      reuseExistingServer: false,
      timeout: 120_000
    },
    {
      command: "python -m http.server 4174 --bind 127.0.0.1 --directory ../../site",
      url: "http://127.0.0.1:4174/method/",
      reuseExistingServer: false,
      timeout: 120_000
    }
  ]
});
