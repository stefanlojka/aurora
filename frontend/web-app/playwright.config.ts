import { defineConfig, devices } from "@playwright/test";

// Runs against a running deployment (default: `docker compose up`, web on :8443).
// Credentials come from the environment, never from the repository:
//   AURORA_DEMO_PASSWORD=... npm run e2e
const baseURL = process.env.AURORA_E2E_BASE_URL ?? "https://localhost:8443";

export default defineConfig({
    testDir: "./e2e",
    timeout: 90_000,
    expect: { timeout: 15_000 },
    retries: process.env.CI ? 1 : 0,
    reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
    use: {
        baseURL,
        // The test browser doesn't know AURORA's own certificate authority. Only on this computer:
        // a test must not send the demo password to a stranger elsewhere.
        ignoreHTTPSErrors: new URL(baseURL).hostname === "localhost",
        trace: "retain-on-failure",
        screenshot: "only-on-failure",
    },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
