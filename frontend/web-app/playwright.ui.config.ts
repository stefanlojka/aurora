import { defineConfig, devices } from "@playwright/test";

// Tests of single screens in a real browser, with the API simulated (tests/mock-api.ts). They
// need no running AURORA: npm test. The journeys through the whole system are in e2e/.
const port = 4173;

export default defineConfig({
    testDir: "./tests",
    outputDir: "./test-results/ui",
    fullyParallel: true,
    timeout: 20_000,
    expect: { timeout: 5_000 },
    forbidOnly: Boolean(process.env.CI),
    reporter: "list",
    use: {
        baseURL: `http://localhost:${port}`,
        locale: "en-GB",
        timezoneId: "UTC",
        trace: "retain-on-failure",
    },
    projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
    webServer: [{
        // The production build, in a folder of its own.
        command: `vite build --outDir node_modules/.ui-tests && vite preview --outDir node_modules/.ui-tests --port ${port} --strictPort`,
        url: `http://localhost:${port}`,
        stdout: "ignore",
    }, {
        // The published demo (demo.spec.ts).
        command: `vite build -c vite.demo.config.ts --outDir ../node_modules/.demo-tests && vite preview -c vite.demo.config.ts --outDir ../node_modules/.demo-tests --port ${port + 1} --strictPort`,
        url: `http://localhost:${port + 1}`,
        stdout: "ignore",
    }],
});
