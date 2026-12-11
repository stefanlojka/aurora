import { defineConfig, devices } from "@playwright/test";

// Runs against a running deployment (default: `docker compose up`, web on :8080).
// Credentials come from the environment, never from the repository:
//   AURORA_DEMO_PASSWORD=... npm run e2e
export default defineConfig({
    testDir: "./e2e",
    timeout: 90_000,
    expect: { timeout: 15_000 },
    retries: process.env.CI ? 1 : 0,
    reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
    use: {
        baseURL: process.env.AURORA_E2E_BASE_URL ?? "http://localhost:8080",
        // For the self-signed certificate of `make dev-cert`:
        //   AURORA_E2E_BASE_URL=https://localhost:8443 AURORA_E2E_SELF_SIGNED=1 npm run e2e
        ignoreHTTPSErrors: process.env.AURORA_E2E_SELF_SIGNED === "1",
        trace: "retain-on-failure",
        screenshot: "only-on-failure",
    },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
