import { expect, test as base, type Locator, type Page } from "@playwright/test";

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

test("a click anywhere in a row of the queue or the document list opens the document", async ({ demo }) => {
    await demo.setViewportSize({ width: 1440, height: 900 });
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByTestId("review-queue").getByRole("row").filter({ hasText: "invoice-invalid-iban.pdf" }).getByText("99.3%").click();
    await expect(demo.getByRole("heading", { name: "invoice-invalid-iban.pdf" })).toBeVisible();
    await demo.getByRole("link", { name: "Documents" }).first().click();
    await demo.getByTestId("documents-table").getByRole("row").filter({ hasText: "contract-service-agreement.pdf" }).getByRole("cell").nth(1).click();
    await expect(demo.getByRole("heading", { name: "contract-service-agreement.pdf" })).toBeVisible();
    await expect(demo).toHaveURL(/#\/documents\//);
});

test("the review queue and the document list fit their cards at every width, without scrolling sideways", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    for (const list of ["review-queue", "documents-table"]) {
        if (list === "documents-table") await demo.getByRole("link", { name: "Documents" }).first().click();
        const table = demo.getByTestId(list);
        await expect(table.getByRole("link")).toHaveCount(13);
        for (const width of [900, 1024, 1200, 1280, 1440, 1536]) {
            await demo.setViewportSize({ width, height: 900 });
            await expect.poll(() => table.evaluate((t) => { const frame = t.closest(".MuiTableContainer-root")!; return frame.scrollWidth - frame.clientWidth; }), `${list} at ${width} px`).toBe(0);
        }
    }
    // On a laptop each row of the queue stays on one line, whatever its reasons.
    await demo.getByRole("link", { name: "Review queue" }).first().click();
    await demo.setViewportSize({ width: 1280, height: 900 });
    const rows = demo.getByTestId("review-queue").locator("tbody tr");
    await expect(rows).toHaveCount(13);
    await expect.poll(async () => { const h = await rows.evaluateAll((r) => r.map((x) => x.getBoundingClientRect().height)); return Math.max(...h) - Math.min(...h); }).toBeLessThan(3);
});

test("a visitor corrects the IBAN, approves, and sees what another system receives", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await expect(demo.getByTestId("review-queue").getByRole("link")).toHaveCount(13);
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

test("the tour leads through one invoice to the approval, and follows what the visitor does", async ({ demo }) => {
    await demo.setViewportSize({ width: 1280, height: 720 });
    await demo.getByRole("button", { name: "Take the tour" }).click();
    const tour = demo.getByRole("region", { name: "Tour" });
    const iban = demo.getByTestId("field-iban");
    const approve = demo.getByRole("button", { name: "Approve", exact: true });
    await expect(tour).toContainText("Step 1 of 4");
    await expect(iban).toBeInViewport({ ratio: 1 });
    await expect(iban).toHaveCSS("outline-style", "solid");
    await tour.getByRole("button", { name: "Next" }).click();
    await expect(tour).toContainText("Step 2 of 4");

    // Whoever looks around finds the way back, and the tour goes on where it was.
    await demo.getByRole("link", { name: "Models" }).click();
    await tour.getByRole("button", { name: "Back to the invoice" }).click();
    await expect(tour).toContainText("Step 2 of 4");
    // Confirming the value on the page is a decision, but it doesn't make the IBAN right.
    await iban.getByRole("button", { name: "confirm iban" }).click();
    await expect(tour).toContainText("Step 2 of 4");
    await iban.getByRole("button", { name: "correct iban" }).click();
    await iban.getByLabel("iban value").fill("SE45 5000 0000 0583 9825 7467"); // a slip of the pen
    await iban.getByRole("button", { name: "Save" }).click();
    await expect(iban).toContainText("SE4550000000058398257467");
    await expect(tour).toContainText("Step 2 of 4");
    await iban.getByRole("button", { name: "correct iban" }).click();
    await iban.getByLabel("iban value").fill(await tour.locator("code").innerText());
    await iban.getByRole("button", { name: "Save" }).click();

    await expect(tour).toContainText("Step 3 of 4");
    await expect(approve).toBeInViewport({ ratio: 1 });
    await expect(approve).toHaveCSS("outline-style", "solid");
    await approve.click();
    await expect(tour).toContainText("Step 4 of 4");
    await tour.getByRole("button", { name: "Show what is passed on" }).click();
    await expect(demo.getByTestId("approved-results")).toContainText('"iban": "SE4550000000058398257466"');
    await demo.getByRole("button", { name: "Close" }).click();
    await tour.getByRole("button", { name: "Finish" }).click();
    await expect(tour).toHaveCount(0);
});

test("on a phone the tour stays in sight and leaves room for the field it speaks of", async ({ demo }) => {
    await demo.setViewportSize({ width: 390, height: 844 });
    await demo.getByRole("button", { name: "Take the tour" }).click();
    const tour = demo.getByRole("region", { name: "Tour" });
    await tour.getByRole("button", { name: "Next" }).click();
    await expect(tour).toBeInViewport({ ratio: 1 });
    const correct = demo.getByRole("button", { name: "correct iban" });
    const uncovered = async (what: Locator) => { const [a, b] = [await what.boundingBox(), await tour.boundingBox()]; return a!.y > 56 && a!.y + a!.height < b!.y; };
    await expect.poll(() => uncovered(correct)).toBe(true);
    await expect(tour).toContainText("Tap Correct below the IBAN");
    await correct.click();
    await expect(demo.getByLabel("iban value")).toBeVisible();
    await expect.poll(() => demo.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    await demo.getByLabel("iban value").fill("SE45 5000 0000 0583 9825 7466");
    await demo.getByTestId("field-iban").getByRole("button", { name: "Save" }).click();
    await expect.poll(() => uncovered(demo.getByRole("button", { name: "Approve", exact: true }))).toBe(true);
});

test("on a poor scan of an invoice only the supplier's name is missing, and a visitor enters it", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "invoice-poor-scan.png" }).click();
    await expect(demo.getByTestId("field-total_amount")).toContainText("7844.38");
    const approve = demo.getByRole("button", { name: "Approve", exact: true });
    await expect(approve).toBeDisabled();
    await expect(demo.getByText("1 flagged field(s) still need a decision")).toBeVisible();
    const vendor = demo.getByTestId("field-vendor_name");
    // The language model only has the text that was read, so it repeats the misreading.
    const panel = demo.getByRole("region", { name: "Suggestions" });
    await expect(panel).toContainText("recorded on 2026-12-30");
    await panel.getByRole("button", { name: /^Suggest/ }).click();
    await expect(demo.getByTestId("suggestion-vendor_name")).toContainText("Kvarngardens Rértjanst:AB");
    await expect(approve).toBeDisabled();
    await vendor.getByRole("button", { name: "correct vendor_name" }).click();
    await vendor.getByLabel("vendor_name value").fill("Kvarngårdens Rörtjänst AB");
    await vendor.getByRole("button", { name: "Save" }).click();
    await approve.click();
    await demo.getByRole("button", { name: "Approved results (1)" }).click();
    for (const part of ['"vendor_name": "Kvarngårdens Rörtjänst AB"', '"iban": "SE3802089381502128823576"']) await expect(demo.getByTestId("approved-results")).toContainText(part);
});

test("rejecting the invoice ends the tour with a word about it", async ({ demo }) => {
    await demo.getByRole("button", { name: "Take the tour" }).click();
    await demo.getByRole("button", { name: "Reject document" }).click();
    await demo.getByLabel("Reason").fill("Wrong account");
    await demo.getByRole("button", { name: "Reject", exact: true }).click();
    const tour = demo.getByRole("region", { name: "Tour" });
    await expect(tour).toContainText("You rejected the invoice");
    await tour.getByRole("button", { name: "End the tour" }).click();
    await expect(tour).toHaveCount(0);
});

test("a visitor makes a receipt of what AURORA took for an invoice, and finds its fields filled in", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "receipt-bakery-scan.png" }).click();
    await expect(demo.getByTestId("field-iban")).toBeVisible();
    await expect(demo.getByRole("button", { name: "reject currency" })).toBeDisabled(); // an invoice needs one
    await demo.getByRole("combobox", { name: "Document type" }).click();
    await demo.getByRole("option", { name: "Receipt" }).click();
    await expect(demo.getByTestId("field-iban")).toHaveCount(0);
    await expect(demo.getByText("type always reviewed")).toBeVisible();

    await expect(demo.getByTestId("field-receipt_date")).toContainText("2025-11-14");
    await expect(demo.getByTestId("field-total_amount")).toContainText("154.00");
    const approve = demo.getByRole("button", { name: "Approve", exact: true });
    await expect(approve).toBeDisabled();
    await demo.getByRole("button", { name: "confirm total_amount" }).click();
    // The rules took the address for the shop, and say that they guessed.
    const shop = demo.getByTestId("field-vendor_name");
    await expect(shop).toContainText("extraction uncertain");
    await shop.getByRole("button", { name: "correct vendor_name" }).click();
    await shop.getByLabel("vendor_name value").fill("Lindgården Bakery & Café");
    await shop.getByRole("button", { name: "Save" }).click();
    await demo.getByRole("button", { name: "reject currency" }).click(); // a receipt needs none
    await approve.click();
    await demo.getByRole("button", { name: "Approved results (1)" }).click();
    for (const part of ['"document_type": "receipt"', '"receipt_date": "2025-11-14"', '"total_amount": "154.00"']) {
        await expect(demo.getByTestId("approved-results")).toContainText(part);
    }
});

test("a Swedish receipt's short date is read year first, and its total after the rounding, both with a warning", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "receipt-swedish-scan.png" }).click();
    await demo.getByRole("combobox", { name: "Document type" }).click();
    await demo.getByRole("option", { name: "Receipt" }).click();
    await expect(demo.getByTestId("field-receipt_date")).toContainText("2026-03-14");
    await demo.getByTestId("field-receipt_date").getByText("extraction uncertain").hover();
    await expect(demo.getByRole("tooltip").filter({ hasText: "read year first" })).toBeVisible();
    await expect(demo.getByTestId("field-total_amount")).toContainText("1704.00");
    await expect(demo.getByTestId("field-total_amount")).toContainText("extraction uncertain");
    await expect(demo.getByTestId("field-currency")).toContainText("SEK");
    // The first OCR reading has "Angsladans"; the Swedish-only one brings the marks back.
    await expect(demo.getByTestId("field-vendor_name")).toContainText("Ängsladans Trädgård");
    await expect(demo.getByTestId("field-vendor_name")).toContainText("extraction uncertain");
});

test("a visitor asks for suggestions, and decides about each", async ({ demo }) => {
    await expect(demo.getByRole("dialog")).toContainText("Claude from Anthropic was used only to record this demo");
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "medical-form-scan.png" }).click();
    const panel = demo.getByRole("region", { name: "Suggestions" });
    await expect(panel).toContainText("It is only this demo's example");
    await expect(panel).toContainText("nothing is sent. In AURORA you connect a model of your choice, local or from a provider");
    await panel.getByRole("button", { name: /^Suggest/ }).click();
    await expect(panel).toContainText("Waiting for");
    await expect(panel).toContainText("need your decision");
    const approve = demo.getByRole("button", { name: "Approve", exact: true });
    await expect(approve).toBeDisabled();

    await demo.getByRole("button", { name: "use 5 March 2026 for issue_date" }).click();
    await demo.getByRole("button", { name: "use Ida Öberg for patient_name" }).click();
    for (const name of ["incapacity_from", "incapacity_to", "physician_name"]) await demo.getByRole("button", { name: `use suggestion for ${name}` }).click();
    await approve.click();
    await expect(demo.getByText("Approved by reviewer@aurora.example (human)")).toBeVisible();
    await demo.getByRole("button", { name: "Approved results (1)" }).click();
    for (const part of ['"patient_name": "Ida Öberg"', '"issue_date": "2026-03-05"']) await expect(demo.getByTestId("approved-results")).toContainText(part);
});

test("every page of the demo opens, and starting over forgets the decisions", async ({ demo }) => {
    await demo.getByRole("button", { name: "Open the review queue" }).click();
    await demo.getByRole("link", { name: "application-scan.png" }).click();
    await demo.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(demo.getByRole("button", { name: "Approved results (1)" })).toBeVisible();
    await demo.getByRole("link", { name: "Overview" }).click();
    await expect(demo.getByText("Awaiting review")).toBeVisible();
    await demo.getByRole("link", { name: "Documents", exact: true }).click();
    await expect(demo.getByTestId("documents-table").getByRole("link")).toHaveCount(13);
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

test("a low window shows the introduction's button and whose choice the model is without scrolling", async ({ demo }) => {
    await demo.setViewportSize({ width: 1200, height: 720 });
    const dialog = demo.getByRole("dialog");
    for (const font of ["", "* { font-family: Verdana, 'DejaVu Sans', sans-serif !important }"]) { // text is wider on some computers
        if (font) await demo.addStyleTag({ content: font });
        for (const name of ["Take the tour", "Open the review queue"]) await expect(dialog.getByRole("button", { name })).toBeInViewport({ ratio: 1 });
        await expect(dialog.getByText("You choose the language model:")).toBeInViewport({ ratio: 1 });
        await expect(dialog.getByText("Claude from Anthropic was used only to record this demo")).toBeInViewport({ ratio: 1 });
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
    await expect(frame.getByTestId("review-queue").getByRole("link")).toHaveCount(13);
});
