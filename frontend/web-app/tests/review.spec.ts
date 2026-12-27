import type { Page } from "@playwright/test";
import type { Results } from "../src/api/types";
import { approved, document, field, page as documentPage, prediction, reason, results, run } from "./data";
import { expect, image, ok, problem, test, type MockApi } from "./mock-api";

const DOC = "/documents/doc-1";
const low = [reason("low_confidence", "Below the threshold")];

/** The review screen; what `show` returns is what the API answers at that moment. */
async function open(page: Page, api: MockApi, show: () => Results) {
    api.on(`GET ${DOC}/results`, () => ok(show()))
        .on(`GET ${DOC}/pages`, ok([documentPage(1), documentPage(2)]))
        .on("GET /document-types", ok({ invoice: [], contract: [] }))
        .on(`GET ${DOC}/pages/1/image`, image).on(`GET ${DOC}/pages/2/image`, image);
    await page.goto("/review/doc-1");
    await expect(page.getByRole("heading", { name: /^Review: / })).toBeVisible();
}

test.beforeEach(({ signIn }) => signIn("reviewer"));

test("a document can be approved only when every flagged field is decided", async ({ page, api }) => {
    let iban = field("iban", { review_reasons: low, confidence: 0.2 });
    await open(page, api, () => results({ fields: [iban, field("vendor")] }));
    api.on("POST /documents/doc-1/review/fields/field-iban", () => { iban = { ...iban, status: "confirmed", final_value: iban.value }; return ok(); })
        .on("POST /documents/doc-1/review/approve", ok())
        .on(`GET ${DOC}`, ok({ document: document({ status: "APPROVED" }), run: run(), stages: [], prediction: null }));
    const approve = page.getByRole("button", { name: "Approve" });
    await expect(approve).toBeDisabled();
    await expect(page.getByText("1 flagged field(s) still need a decision")).toBeVisible();

    await page.getByRole("button", { name: "confirm iban" }).click();
    await expect(page.getByTestId("field-iban")).toContainText("confirmed");
    expect(api.sent("POST /documents/doc-1/review/fields/field-iban")[0].body).toEqual({ action: "confirm" });

    await page.getByLabel(/^Comment/).fill("checked");
    await approve.click();
    await expect(page).toHaveURL(/\/documents\/doc-1$/);
    expect(api.sent("POST /documents/doc-1/review/approve").map((c) => c.body)).toEqual([{ comment: "checked" }]);
});

test("a correction is sent, and the predicted value stays visible", async ({ page, api }) => {
    let iban = field("iban", { value: "SE00", review_reasons: low });
    await open(page, api, () => results({ fields: [iban] }));
    api.on("POST /documents/doc-1/review/fields/field-iban", () => { iban = { ...iban, status: "corrected", final_value: "SE11" }; return ok(); });
    await page.getByRole("button", { name: "correct iban" }).click();
    await expect(page.getByLabel("iban value")).toHaveValue("SE00");
    await page.getByLabel("iban value").fill("SE11");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByTestId("field-iban")).toContainText("SE11");
    await expect(page.getByTestId("field-iban")).toContainText("predicted: SE00");
    expect(api.sent("POST /documents/doc-1/review/fields/field-iban")[0].body).toEqual({ action: "correct", value: "SE11" });
});

test("a refused correction says why, and the typed value isn't lost", async ({ page, api }) => {
    await open(page, api, () => results({ fields: [field("due_date", { data_type: "date", value: "2026-01-31", review_reasons: low })] }));
    api.on("POST /documents/doc-1/review/fields/field-due_date",
        problem(422, "The value isn't valid", "validation_failed", { errors: [{ field: "due_date", message: "not a date" }] }));
    await page.getByRole("button", { name: "correct due_date" }).click();
    await page.getByLabel("due_date value").fill("31 Feb");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("alert")).toHaveText("The value isn't valid (due_date: not a date)");
    await expect(page.getByLabel("due_date value")).toHaveValue("31 Feb");
});

test("a required field can't be rejected, and a missing value can't be confirmed", async ({ page, api }) => {
    await open(page, api, () => results({ fields: [field("total", { required: true }), field("iban", { value: null })] }));
    await expect(page.getByRole("button", { name: "reject total" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "confirm total" })).toBeEnabled();
    await expect(page.getByRole("button", { name: "confirm iban" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "reject iban" })).toBeEnabled();
    await expect(page.getByTestId("field-iban")).toContainText("not found");
});

test("a likely missed value shows why, marks its label, and is entered or rejected", async ({ page, api }) => {
    const message = "The document mentions an end date, but no value could be read. Enter it, or reject the field if the document has none.";
    let end = field("end_date", {
        data_type: "date", value: null, raw_value: null, confidence: null, page_number: 2, bboxes: [{ x0: 0.1, y0: 0.1, x1: 0.2, y1: 0.12 }],
        review_reasons: [reason("field_likely_missed", message)],
    });
    await open(page, api, () => results({ fields: [end] }));
    api.on("POST /documents/doc-1/review/fields/field-end_date", () => { end = { ...end, status: "rejected" }; return ok(); });
    const row = page.getByTestId("field-end_date");
    await expect(row).toContainText("not found");
    await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "confirm end_date" })).toBeDisabled();

    await row.getByText("field likely missed").hover();
    await expect(page.getByRole("tooltip")).toHaveText(message);
    await expect(page.getByAltText("Page 2")).toBeVisible();
    await expect(page.getByTitle("end_date", { exact: true })).toHaveCount(1);

    await page.getByRole("button", { name: "reject end_date" }).click();
    await expect(row).toContainText("rejected");
    expect(api.sent("POST /documents/doc-1/review/fields/field-end_date")[0].body).toEqual({ action: "reject" });
    await expect(page.getByRole("button", { name: "Approve" })).toBeEnabled();
});

test("a document that isn't in review can't be changed", async ({ page, api }) => {
    await open(page, api, () => results({ document: document({ status: "APPROVED" }), fields: [field("iban")] }));
    await expect(page.getByRole("alert")).toContainText("it is not awaiting review");
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    for (const action of ["confirm", "correct", "reject"]) {
        await expect(page.getByRole("button", { name: `${action} iban` })).toBeDisabled();
    }
});

test("changing the document type sends the new one", async ({ page, api }) => {
    let current = "invoice";
    await open(page, api, () => results({ document: document({ document_type: current }) }));
    api.on("POST /documents/doc-1/review/classification", () => { current = "contract"; return ok(); });
    const type = page.getByRole("combobox", { name: "Document type" });
    await type.click();
    await page.getByRole("option", { name: "Contract" }).click();
    await expect(type).toHaveText("Contract");
    expect(api.sent("POST /documents/doc-1/review/classification")[0].body).toEqual({ document_type: "contract" });
});

test("rejecting needs a reason and warns when a result is already published", async ({ page, api }) => {
    await open(page, api, () => results({ approved: approved() }));
    api.on("POST /documents/doc-1/review/reject", ok()).on("GET /review/queue", ok({ items: [], total: 0 }));
    await page.getByRole("button", { name: "Reject document" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("alert")).toContainText("Rejecting withdraws it. Systems that ask AURORA for changes learn this");
    const reject = dialog.getByRole("button", { name: "Reject" });
    await dialog.getByLabel("Reason").fill("  x ");
    await expect(reject).toBeDisabled();
    await dialog.getByLabel("Reason").fill("wrong company");
    await reject.click();
    await expect(page).toHaveURL(/\/review$/);
    expect(api.sent("POST /documents/doc-1/review/reject").map((c) => c.body)).toEqual([{ reason: "wrong company" }]);
});

test("a failed rejection is shown in its dialog, and a double click sends it once", async ({ page, api }) => {
    await open(page, api, () => results());
    let answer = () => {};
    api.on("POST /documents/doc-1/review/reject", async () => {
        await new Promise<void>((resolve) => { answer = resolve; });
        return problem(503, "The database is unavailable");
    });
    await page.getByRole("button", { name: "Reject document" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Reason").fill("wrong company");
    await dialog.getByRole("button", { name: "Reject" }).dblclick({ delay: 50 });
    await expect.poll(() => api.sent("POST /documents/doc-1/review/reject").length).toBe(1);
    await expect(dialog.getByRole("button", { name: "Reject" })).toBeDisabled();
    answer();
    await expect(dialog.getByRole("alert")).toHaveText("The database is unavailable");
    expect(api.sent("POST /documents/doc-1/review/reject")).toHaveLength(1);
});

test("a field's evidence is shown on its page, one box per line", async ({ page, api }) => {
    const word = (x0: number, y0: number) => ({ x0, y0, x1: x0 + 0.1, y1: y0 + 0.02 });
    await open(page, api, () => results({ fields: [
        field("vendor", { bboxes: [word(0.1, 0.1)] }),
        // Three words on one line, then one on the next.
        field("address", { page_number: 2, bboxes: [word(0.1, 0.5), word(0.21, 0.5), word(0.32, 0.5), word(0.1, 0.53)] }),
    ] }));
    await expect(page.getByAltText("Page 1")).toBeVisible();
    await expect(page.getByTitle("vendor")).toHaveCount(1);
    await expect(page.getByTitle("address")).toHaveCount(0);

    await page.getByTestId("field-address").hover();
    await expect(page.getByAltText("Page 2")).toBeVisible();
    await expect(page.getByTitle("address")).toHaveCount(2);
    const line = await page.getByTitle("address").first().evaluate((e) => [(e as HTMLElement).offsetLeft, (e as HTMLElement).offsetWidth]
        .map((v) => v / (e.parentElement!.clientWidth)));
    expect(line[0]).toBeCloseTo(0.1, 2);
    expect(line[1]).toBeCloseTo(0.32, 2);
});

test("a late failure of one page's image doesn't hide the next page", async ({ page, api }) => {
    let fail = () => {};
    const failed = new Promise<void>((resolve) => { fail = resolve; });
    await open(page, api, () => results());
    api.on(`GET ${DOC}/pages/2/image`, async () => { await failed; return problem(503, "Storage unavailable"); });
    await page.getByRole("tab", { name: "Page 2" }).click();
    await expect.poll(() => api.sent(`GET ${DOC}/pages/2/image`).length).toBe(1);
    await page.getByRole("tab", { name: "Page 1" }).click();
    await expect(page.getByAltText("Page 1")).toBeVisible();
    const answered = page.waitForResponse(/pages\/2\/image/);
    fail();
    await answered;
    await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 100)));
    await expect(page.getByAltText("Page 1")).toBeVisible();
});

test("pages that can't be loaded are reported", async ({ page, api }) => {
    await open(page, api, () => results());
    api.on(`GET ${DOC}/pages`, problem(422, "Pages unavailable"));
    await page.reload();
    await expect(page.getByRole("alert")).toHaveText("Pages unavailable");
});

for (const [name, path] of [["review page", "/review/doc-1"], ["document page", "/documents/doc-1"]]) {
    test(`the ${name} says why a known supplier raises no question`, async ({ page, api }) => {
        const note = page.getByText("Known supplier: confirmed on 2 earlier invoices with this account");
        const routing = { review_required: false, decision: "straight_through", document_reasons: [], field_reasons: {}, classification_threshold: 0.6, field_threshold: 0.5 };
        const show = (vendor: Parameters<typeof field>[1], invoices?: number) => {
            const shown = run({ routing: { ...routing, known_supplier_invoices: invoices } });
            api.on(`GET ${DOC}`, ok({ document: document(), run: shown, stages: [], prediction: null }))
                .on(`GET ${DOC}/results`, ok(results({ run: shown, fields: [field("vendor_name", vendor), field("iban")] })))
                .on(`GET ${DOC}/pages`, ok([documentPage(1)])).on("GET /document-types", ok({ invoice: [] })).on(`GET ${DOC}/pages/1/image`, image);
        };
        show({}, 2);
        await page.goto(path);
        await expect(note).toHaveCount(1);
        for (const [vendor, invoices] of [[{}, 0], [{}, undefined], [{ status: "corrected", final_value: "other" }, 2]] as const) {
            show(vendor, invoices);
            await page.reload();
            await expect(page.getByText("vendor_name").first()).toBeVisible();
            await expect(note).toHaveCount(0);
        }
    });

    for (const [reason, words] of [["vendor_settled_by_letterhead", "this name stands at the top of the page"], ["vendor_settled_by_signs", "several signs on the invoice agree on this name"]]) test(`the ${name} says why a vendor without a label raises no question: ${reason}`, async ({ page, api }) => {
        const note = page.getByText(`No label names the vendor: ${words}`);
        const routing = { review_required: false, decision: "straight_through", document_reasons: [], field_reasons: {}, classification_threshold: 0.6, field_threshold: 0.5 };
        for (const [extra, shown] of [[{ [reason]: true }, 1], [{ [reason]: false }, 0], [{}, 0]] as const) {
            const current = run({ routing: { ...routing, ...extra } });
            api.on(`GET ${DOC}`, ok({ document: document(), run: current, stages: [], prediction: null }))
                .on(`GET ${DOC}/results`, ok(results({ run: current, fields: [field("vendor_name"), field("iban")] })))
                .on(`GET ${DOC}/pages`, ok([documentPage(1)])).on("GET /document-types", ok({ invoice: [] })).on(`GET ${DOC}/pages/1/image`, image);
            await page.goto(path);
            await expect(page.getByText("vendor_name").first()).toBeVisible();
            await expect(note).toHaveCount(shown);
        }
    });
}

for (const [name, path] of [["review page", "/review/doc-1"], ["document page", "/documents/doc-1"]]) {
    test(`the ${name} says why a type the model is unsure of raises no question`, async ({ page, api }) => {
        const note = page.getByText("The page itself shows the type");
        const routing = { review_required: false, decision: "straight_through", document_reasons: [], field_reasons: {}, classification_threshold: 0.6, field_threshold: 0.5 };
        for (const [extra, shown] of [[{ type_settled_by_evidence: true }, 1], [{ type_settled_by_evidence: false }, 0], [{}, 0]] as const) {
            const current = run({ routing: { ...routing, ...extra } });
            const unsure = { ...prediction, confidence: 0.4 };
            api.on(`GET ${DOC}`, ok({ document: document(), run: current, stages: [], prediction: unsure }))
                .on(`GET ${DOC}/results`, ok(results({ run: current, prediction: unsure, fields: [field("vendor_name")] })))
                .on(`GET ${DOC}/pages`, ok([documentPage(1)])).on("GET /document-types", ok({ invoice: [] })).on(`GET ${DOC}/pages/1/image`, image);
            await page.goto(path);
            await expect(page.getByText("vendor_name").first()).toBeVisible();
            await expect(note).toHaveCount(shown);
        }
    });
}

test("cancelling a correction forgets what was typed", async ({ page, api }) => {
    await open(page, api, () => results({ fields: [field("iban", { value: "SE00", review_reasons: low })] }));
    await page.getByRole("button", { name: "correct iban" }).click();
    await page.getByLabel("iban value").fill("typed by mistake");
    await page.getByRole("button", { name: "Cancel" }).click();
    await page.getByRole("button", { name: "correct iban" }).click();
    await expect(page.getByLabel("iban value")).toHaveValue("SE00");
});

test("the error shown is the one of the last action", async ({ page, api }) => {
    await open(page, api, () => results({ fields: [field("iban")] }));
    api.on("POST /documents/doc-1/review/fields/field-iban", problem(409, "The field was changed meanwhile"))
        .on("POST /documents/doc-1/review/approve", problem(503, "The database is unavailable"))
        .on("POST /documents/doc-1/review/reject", problem(503, "Not rejected"));
    const alert = page.getByRole("alert");
    await page.getByRole("button", { name: "confirm iban" }).click();
    await expect(alert).toHaveText("The field was changed meanwhile");
    await page.getByRole("button", { name: "Approve" }).click();
    await expect(alert).toHaveText("The database is unavailable");
    await page.getByRole("button", { name: "confirm iban" }).click();
    await expect(alert).toHaveText("The field was changed meanwhile");

    const dialog = page.getByRole("dialog");
    await page.getByRole("button", { name: "Reject document" }).click();
    await dialog.getByLabel("Reason").fill("wrong company");
    await dialog.getByRole("button", { name: "Reject" }).click();
    await expect(dialog.getByRole("alert")).toHaveText("Not rejected");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await page.getByRole("button", { name: "Reject document" }).click();
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveCount(0);
});

test("another document starts on its first page, without the last one's comment", async ({ page, api }) => {
    const other = document({ id: "doc-2", filename: "letter.pdf" });
    api.on("GET /documents/doc-2/results", ok(results({ document: other }))).on("GET /documents/doc-2/pages", ok([documentPage(1)]))
        .on("GET /documents/doc-2/pages/1/image", image);
    await open(page, api, () => results());
    await page.getByRole("tab", { name: "Page 2" }).click();
    await page.getByLabel(/^Comment/).fill("about the first one");
    // As the browser's own "back" and "forward" do it: without loading the app again.
    await page.evaluate(() => { history.pushState({}, "", "/review/doc-2"); window.dispatchEvent(new PopStateEvent("popstate")); });
    await expect(page.getByRole("heading", { name: "Review: letter.pdf" })).toBeVisible();
    await expect(page.getByAltText("Page 1")).toBeVisible();
    await expect(page.getByLabel(/^Comment/)).toHaveValue("");
});

test("the keyboard reaches the explanation of a review reason", async ({ page, api }) => {
    await open(page, api, () => results({ fields: [field("iban", { review_reasons: low })] }));
    await page.getByLabel("Document type").focus();
    const chip = page.getByTestId("field-iban").locator(".MuiChip-root");
    for (let i = 0; i < 5 && !(await chip.evaluate((e) => e === window.document.activeElement)); i++) await page.keyboard.press("Tab");
    // By its text: the tooltip of the button before it may still be fading out.
    await expect(page.getByRole("tooltip", { name: "Below the threshold", exact: true })).toBeVisible();
});
