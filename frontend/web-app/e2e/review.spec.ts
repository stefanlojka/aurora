import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

// Reviewer journey from the MVP acceptance criteria: upload -> automatic processing ->
// flagged field reviewed with evidence -> approval -> decision visible in the audit trail.

const password = process.env.AURORA_DEMO_PASSWORD;
const samples = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "samples");

async function signIn(page: Page, email: string) {
    await page.goto("/");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password!);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeHidden();
}

/** A sample made unique per run (uploads are de-duplicated by SHA-256). Bytes after
 * %%EOF are ignored by PDF readers, so the document content is unchanged. */
function uniqueSample(file: string, tag: string): Buffer {
    return Buffer.concat([readFileSync(join(samples, file)), Buffer.from(`\n% e2e ${tag}\n`)]);
}

test.beforeAll(() => {
    if (!password) throw new Error("Set AURORA_DEMO_PASSWORD (see .env) to run the end-to-end tests");
});

test("reviewer corrects a flagged IBAN and approves; the decision is audited", async ({ page }) => {
    const tag = `${Date.now()}`;
    const filename = `e2e-${tag}-invoice.pdf`;
    await signIn(page, "reviewer@aurora.example");

    // Upload into the finance access group.
    await page.getByRole("link", { name: "Documents" }).click();
    await page.getByTestId("upload-input").setInputFiles({
        name: filename, mimeType: "application/pdf", buffer: uniqueSample("invoice-invalid-iban.pdf", tag),
    });
    const row = page.getByTestId("documents-table").getByRole("row", { name: new RegExp(filename) });
    // OCR + classification + extraction run asynchronously in the workers.
    await expect(row.getByText("in review")).toBeVisible({ timeout: 60_000 });

    // Its text can be searched now, also with another form of a word.
    await page.getByLabel(/^Search in text/).fill("invoicing");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.locator("mark").first()).toHaveText(/^invoice/i);
    await page.getByLabel(/^Search in text/).fill(tag); // part of its file name
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByRole("link", { name: filename })).toHaveCount(1);
    await expect(page.getByRole("cell", { name: "file name" })).toBeVisible();

    // Open it from the review queue.
    await page.getByRole("link", { name: "Review" }).first().click();
    // The queue is paged: follow it until the document shows up.
    const link = page.getByTestId("review-queue").getByRole("link", { name: filename });
    const next = page.getByTestId("review-queue-pagination").getByRole("button", { name: "Go to next page" });
    await expect(page.getByTestId("review-queue-pagination")).not.toContainText(/0.0 of 0/); // loaded
    // Each page gets a moment to load before the test decides the document is elsewhere.
    while (!(await link.waitFor({ state: "visible", timeout: 4_000 }).then(() => true, () => false))) {
        await expect(next, "document is not in the review queue").toBeEnabled({ timeout: 1_000 });
        await next.click();
    }
    await link.click();

    // Approval is blocked while a flagged field is unresolved.
    const approve = page.getByRole("button", { name: "Approve" });
    await expect(approve).toBeDisabled();

    // The IBAN fails its checksum: the field shows why it was flagged.
    const iban = page.getByTestId("field-iban");
    await expect(iban.getByText(/validation error/i)).toBeVisible();
    await iban.getByRole("button", { name: "correct iban" }).click();
    await iban.getByLabel("iban value").fill("SE45 5000 0000 0583 9825 7466");
    await iban.getByRole("button", { name: "Save" }).click();
    await expect(iban.getByText("SE4550000000058398257466")).toBeVisible();

    // The vendor has no "Vendor:" label on this invoice, but stands at the top of the page, so it needs
    // no decision. Where this test already approved the invoice with the corrected IBAN, the IBAN on
    // the page is new for a known supplier, and the reviewer confirms the vendor.
    const vendor = page.getByTestId("field-vendor_name");
    const atTheTop = vendor.getByText("No label names the vendor: this name stands at the top of the page");
    await expect(atTheTop.or(page.getByText("1 flagged field(s) still need a decision"))).toBeVisible();
    if (!(await atTheTop.isVisible())) {
        await expect(approve).toBeDisabled();
        await vendor.getByRole("button", { name: "confirm vendor_name" }).click();
    }

    await expect(approve).toBeEnabled();
    await approve.click();

    // Lands on the document; history shows who decided what.
    await expect(page).toHaveURL(/\/documents\/[0-9a-f-]+$/);
    await expect(page.getByText("approved").first()).toBeVisible();
    await page.getByRole("tab", { name: "History & audit" }).click();
    const audit = page.getByTestId("audit-trail");
    await expect(audit.getByRole("cell", { name: "review.correct_field" })).toBeVisible();
    await expect(audit.getByRole("cell", { name: "review.approve" })).toBeVisible();
    await expect(audit.getByRole("cell", { name: "routing.decided" })).toBeVisible();

    // The corrected value can be found, although the page says something else.
    await page.getByRole("link", { name: "Documents" }).first().click();
    await page.getByLabel(/^Search in text/).fill("SE45 5000 0000 0583 9825 7466");
    await page.getByRole("button", { name: "Search" }).click();
    const found = page.getByRole("row", { name: new RegExp(filename) });
    await expect(found.getByText("SE4550000000058398257466")).toBeVisible();
});

test("a finance-only user cannot see social-services documents", async ({ page, request }) => {
    // Arrange through the API as the reviewer (member of both groups).
    const token = (await (await request.post("/api/v1/auth/token", {
        data: { email: "reviewer@aurora.example", password },
    })).json()).access_token as string;
    const tag = `${Date.now()}`;
    const filename = `e2e-${tag}-certificate.pdf`;
    const upload = await request.post("/api/v1/documents", {
        headers: { Authorization: `Bearer ${token}` },
        multipart: {
            access_group: "social-services",
            file: { name: filename, mimeType: "application/pdf", buffer: uniqueSample("medical-certificate-scan.pdf", tag) },
        },
    });
    expect(upload.status()).toBe(202);
    const id = (await upload.json()).document.id as string;

    await signIn(page, "finance.reviewer@aurora.example");
    await page.getByRole("link", { name: "Documents" }).click();
    await expect(page.getByTestId("documents-table")).toBeVisible();
    await expect(page.getByText(filename)).toHaveCount(0);
    // Direct navigation does not reveal that the document exists.
    await page.goto(`/documents/${id}`);
    await expect(page.getByText(/not found/i).first()).toBeVisible();
});

test("the documents list shows the true total and pages through it", async ({ page }) => {
    await signIn(page, "reviewer@aurora.example");
    await page.getByRole("link", { name: "Documents" }).click();
    const pager = page.getByTestId("documents-pagination");
    await expect(pager).toContainText(/1.\d+ of \d+/);
    const total = Number((await pager.innerText()).match(/of (\d+)/)![1]);
    expect(await page.getByRole("heading", { name: "Documents" }).locator("..").getByText(`${total} documents`).count()).toBe(1);

    // Ten per page: no more than ten rows, and the pager offers the rest when there is more.
    await pager.getByRole("combobox").click();
    await page.getByRole("option", { name: "10", exact: true }).click();
    const rows = page.getByTestId("documents-table").locator("tbody tr");
    await expect(rows).toHaveCount(Math.min(10, total));
    if (total > 10) {
        await pager.getByRole("button", { name: "Go to next page" }).click();
        await expect(pager).toContainText(new RegExp(`11.${Math.min(20, total)} of ${total}`));
    }
});

test("signing out ends this device's session on the server; signing out everywhere ends all", async ({ page, browser, request }) => {
    // reader@ is used by no other test here: the last step ends all of a user's sessions.
    const signedIn = page.getByRole("button", { name: "sign out", exact: true });
    const tokenOf = async (device: Page) => (await device.evaluate(() => sessionStorage.getItem("aurora.token")))!;
    const status = async (token: string) =>
        (await request.get("/api/v1/auth/me", { headers: { Authorization: `Bearer ${token}` } })).status();
    const context = await browser.newContext(); // another device: it shares no storage
    const phone = await context.newPage();
    await signIn(page, "reader@aurora.example");
    await signIn(phone, "reader@aurora.example");
    const [onComputer, onPhone] = [await tokenOf(page), await tokenOf(phone)];
    expect([await status(onComputer), await status(onPhone)]).toEqual([200, 200]);

    // The screen doesn't wait for the server, so this test has to.
    const ended = phone.waitForResponse((answer) => answer.url().endsWith("/api/v1/auth/logout"));
    await phone.getByRole("button", { name: "sign out", exact: true }).click();
    await expect(phone.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect((await ended).ok()).toBe(true);
    // The copied token no longer works either, and the other device stays signed in.
    expect([await status(onPhone), await status(onComputer)]).toEqual([401, 200]);
    await page.reload();
    await expect(signedIn).toBeVisible();

    await signIn(phone, "reader@aurora.example");
    const again = await tokenOf(phone);
    await page.getByRole("button", { name: "Sign out on all devices" }).click();
    await page.getByRole("button", { name: "Sign out everywhere" }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect([await status(onComputer), await status(again)]).toEqual([401, 401]);
    await context.close();
});

test("a reprocessed document shows its earlier approval, and rejecting withdraws it", async ({ page, request }) => {
    test.setTimeout(150_000); // the document is processed twice
    const token = (await (await request.post("/api/v1/auth/token", {
        data: { email: "reviewer@aurora.example", password },
    })).json()).access_token as string;
    const headers = { Authorization: `Bearer ${token}` };
    const tag = `${Date.now()}`;
    const upload = await request.post("/api/v1/documents", {
        headers,
        multipart: {
            access_group: "finance",
            file: { name: `e2e-${tag}-rejected.pdf`, mimeType: "application/pdf", buffer: uniqueSample("invoice-invalid-iban.pdf", tag) },
        },
    });
    expect(upload.status()).toBe(202);
    const url = `/api/v1/documents/${(await upload.json()).document.id}`;
    const status = async () => (await (await request.get(url, { headers })).json()).document.status as string;
    await expect.poll(status, { timeout: 60_000 }).toBe("IN_REVIEW");
    const fields = (await (await request.get(`${url}/results`, { headers })).json()).fields as { id: string; name: string; review_reasons: unknown[] }[];
    for (const f of fields.filter((x) => x.review_reasons.length || x.name === "iban")) {
        const data = f.name === "iban" ? { action: "correct", value: "SE45 5000 0000 0583 9825 7466" } : { action: "confirm" };
        expect((await request.post(`${url}/review/fields/${f.id}`, { headers, data })).status()).toBe(200);
    }
    expect((await request.post(`${url}/review/approve`, { headers, data: {} })).status()).toBe(200);

    await signIn(page, "reviewer@aurora.example");
    await page.goto(url.replace("/api/v1", ""));
    const current = page.getByText(/^Approved by reviewer@aurora\.example/);
    const earlier = page.getByText(/An earlier run was approved by reviewer@aurora\.example/);
    await expect(current).toBeVisible();
    await page.getByRole("button", { name: "Reprocess" }).click();
    await expect(page.getByRole("link", { name: "Open review" })).toBeVisible({ timeout: 60_000 });
    await expect(earlier).toBeVisible({ timeout: 60_000 });
    await expect(current).toBeHidden();

    await page.goto(`${url.replace("/api/v1/documents", "/review")}`);
    await page.getByRole("button", { name: "Reject document" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText(/Rejecting withdraws it\. Systems that ask AURORA for changes learn this/)).toBeVisible();
    await dialog.getByLabel("Reason").fill("Not a genuine invoice");
    await dialog.getByRole("button", { name: "Reject" }).click();
    await expect.poll(status).toBe("REJECTED");
    expect((await (await request.get(`${url}/results`, { headers })).json()).approved).toBeNull();
});

test("a reviewer corrects a flagged IBAN on a phone, with its place on the page in view", async ({ browser, request }) => {
    const context = await browser.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true });
    const page = await context.newPage();
    await signIn(page, "reviewer@aurora.example");
    const token = await page.evaluate(() => sessionStorage.getItem("aurora.token"));
    const headers = { Authorization: `Bearer ${token}` };
    const tag = `${Date.now()}`;
    const upload = await request.post("/api/v1/documents", {
        headers,
        multipart: {
            access_group: "finance",
            file: { name: `e2e-${tag}-phone.pdf`, mimeType: "application/pdf", buffer: uniqueSample("invoice-invalid-iban.pdf", tag) },
        },
    });
    expect(upload.status()).toBe(202);
    const id = (await upload.json()).document.id as string;
    const status = async () => (await (await request.get(`/api/v1/documents/${id}`, { headers })).json()).document.status as string;
    await expect.poll(status, { timeout: 60_000 }).toBe("IN_REVIEW");

    await page.goto(`/review/${id}`);
    const iban = page.getByTestId("field-iban");
    await iban.evaluate((e) => e.scrollIntoView());
    const place = iban.getByRole("button", { name: "show iban on page 1" });
    await expect(place.locator("img")).toBeVisible();
    for (const part of [place, place.getByTitle("iban"), iban.getByRole("button", { name: "correct iban" })]) {
        await expect(part).toBeInViewport({ ratio: 1 });
    }
    await iban.getByRole("button", { name: "correct iban" }).tap();
    await iban.getByLabel("iban value").fill("SE45 5000 0000 0583 9825 7466");
    await iban.getByRole("button", { name: "Save" }).tap();
    await expect(iban).toContainText("SE4550000000058398257466");

    // Whatever else the model flagged.
    const approve = page.getByRole("button", { name: "Approve" });
    const fields = (await (await request.get(`/api/v1/documents/${id}/results`, { headers })).json()).fields as { name: string; status: string; review_reasons: unknown[] }[];
    for (const f of fields.filter((x) => x.review_reasons.length && x.status === "pending")) {
        await page.getByRole("button", { name: `confirm ${f.name}` }).tap();
        await expect(page.getByTestId(`field-${f.name}`)).toContainText("confirmed");
    }
    await approve.tap();
    await expect.poll(status).toBe("APPROVED");
    await context.close();
});

test("pages fit the window on a laptop, a tablet and a phone", async ({ page }) => {
    await signIn(page, "admin@aurora.example");
    for (const width of [1280, 1024, 390]) {
        await page.setViewportSize({ width, height: 800 });
        for (const path of ["/", "/documents", "/review", "/models", "/admin"]) {
            await page.goto(path);
            await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
            await page.waitForLoadState("networkidle");
            const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
            expect(extra, `${path} is too wide at ${width} px`).toBe(0);
        }
    }
    // A wide table would scroll inside its frame: on a laptop the models' buttons are in view without that.
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/models");
    const report = await page.getByRole("button", { name: "Report" }).first().boundingBox();
    expect(report!.x + report!.width).toBeLessThanOrEqual(1280);
});

test("pages that don't exist or aren't allowed say so", async ({ page }) => {
    await signIn(page, "finance.reviewer@aurora.example");
    await expect(page).toHaveTitle("Overview · AURORA");
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1, name: "No access" })).toBeVisible();
    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
    await expect(page).toHaveURL(/no-such-page$/);
    await page.goto("/documents/not-an-id");
    await expect(page.getByRole("heading", { level: 1, name: "Document not found" })).toBeVisible();
    await expect(page).toHaveTitle("Document not found · AURORA");
});
