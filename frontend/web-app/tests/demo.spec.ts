import { expect, test as base, type Page } from "@playwright/test";

// The published demo: its own build, on a server that has files only (playwright.ui.config.ts).
const DEMO = "http://localhost:4174/";

/** Opens the demo. Everything it loads must come from its own folder, and nothing may fail. */
const test = base.extend<{ demo: Page }>({
    demo: async ({ page }, use) => {
        const trouble: string[] = [];
        page.on("pageerror", (error) => trouble.push(error.message));
        page.on("request", (r) => { if (r.method() !== "GET" || !/^(blob:|data:|http:\/\/localhost:4174\/(?!api))/.test(r.url())) trouble.push(`${r.method()} ${r.url()}`); });
        page.on("response", (r) => { if (r.status() >= 400) trouble.push(`${r.status()} ${r.url()}`); });
        await page.goto(DEMO);
        await use(page);
        expect(trouble).toEqual([]);
    },
});

test("a visitor corrects the IBAN, approves, and sees what another system receives", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await expect(demo.getByTestId("review-queue").getByRole("link")).toHaveCount(9);
    await demo.getByRole("link", { name: "invoice-invalid-iban.pdf" }).click();
    await expect(demo.getByAltText("Page 1").first()).toBeVisible();
    const approve = demo.getByRole("button", { name: "Approve", exact: true });
    await expect(approve).toBeDisabled();

    const iban = demo.getByTestId("field-iban");
    await iban.getByRole("button", { name: "confirm iban" }).click(); // as on the page, but not valid
    await approve.click();
    await expect(demo.getByRole("alert").filter({ hasText: "Correct these values before approval" })).toBeVisible();

    await iban.getByRole("button", { name: "correct iban" }).click();
    await iban.getByLabel("iban value").fill("SE45 5000 0000 0583 9825 7466");
    await iban.getByRole("button", { name: "Save" }).click();
    await approve.click();
    await expect(demo.getByText("Approved by reviewer@aurora.example (human)")).toBeVisible();
    await demo.getByRole("tab", { name: "History & audit" }).click();
    await expect(demo.getByTestId("audit-trail").getByRole("cell", { name: "review.correct_field" })).toBeVisible();

    await demo.getByRole("button", { name: "Approved results (1)" }).click();
    await expect(demo.getByTestId("approved-results")).toContainText('"iban": "SE4550000000058398257466"');
});

test("every page of the demo opens, and starting over forgets the decisions", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "application-scan.png" }).click();
    await demo.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(demo.getByRole("button", { name: "Approved results (1)" })).toBeVisible();
    await demo.getByRole("link", { name: "Overview" }).click();
    await expect(demo.getByText("Awaiting review")).toBeVisible();
    await demo.getByRole("link", { name: "Documents", exact: true }).click();
    await expect(demo.getByTestId("documents-table").getByRole("link")).toHaveCount(9);
    await demo.getByLabel(/^Search in text/).fill("Rosendal");
    await demo.getByRole("button", { name: "Search" }).click();
    await expect(demo.locator("mark").first()).toHaveText("Rosendal");
    await demo.getByRole("link", { name: "Models" }).click();
    await demo.getByRole("button", { name: "Report" }).first().click();
    await expect(demo.getByRole("dialog").getByRole("heading").first()).toBeVisible();
    await demo.keyboard.press("Escape");
    await expect(demo.getByRole("link", { name: "Administration" })).toHaveCount(0);

    for (const start of ["Start over", "sign out"]) {
        await demo.getByRole("button", { name: start, exact: true }).click();
        await expect(demo.getByRole("button", { name: "Open the review queue" })).toBeVisible();
        await demo.getByRole("button", { name: "Look around" }).click();
        await expect(demo.getByRole("button", { name: "Approved results (0)" })).toBeVisible();
    }
});

test("the demo works inside another site when the browser forbids it storage", async ({ page }) => {
    await page.addInitScript(() => {
        for (const name of ["sessionStorage", "localStorage"]) {
            Object.defineProperty(window, name, { configurable: true, get() { throw new DOMException("Access is denied", "SecurityError"); } });
        }
    });
    await page.goto(DEMO);
    await page.setContent(`<iframe src="${DEMO}" width="1200" height="800"></iframe>`);
    const frame = page.frameLocator("iframe");
    await frame.getByRole("button", { name: "Open the review queue" }).click();
    await expect(frame.getByTestId("review-queue").getByRole("link")).toHaveCount(9);
});
