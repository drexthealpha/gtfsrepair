import { defineConfig, devices } from "@playwright/test";

// E2E_URL is the live address; without it the tests start the app from this folder.
const url = process.env["E2E_URL"] || undefined;

export default defineConfig({
  testDir: "e2e",
  timeout: 180_000,
  retries: 0,
  workers: 1, // one job per user at a time, and every test is the same user
  reporter: [
    ["list"],
    ["html", { open: "never" }],
    ["json", { outputFile: "e2e-report.json" }],
  ],
  use: { baseURL: url ?? "http://127.0.0.1:8080", trace: "retain-on-failure" },
  projects: [
    { name: "laptop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  ...(url
    ? {}
    : {
        webServer: {
          command: "python -m gtfsrepair.api.app",
          url: "http://127.0.0.1:8080/health/liveliness",
          timeout: 60_000,
          env: { GTFSREPAIR_JOBS_PER_DAY: "50", GTFSREPAIR_DATA: "data/e2e", GTFSREPAIR_CASSETTES: "eval/demo_cassettes", CLAUDE_DAILY_CAP_USD: "1", CLAUDE_MONTHLY_CAP_USD: "1" },
        },
      }),
});
