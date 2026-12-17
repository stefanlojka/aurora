import { approved, document, field, reason, results, run } from "./data";
import { expect, ok, problem, test, type MockApi } from "./mock-api";
import type { DocumentOut, Results } from "../src/api/types";

const listed = (...documents: DocumentOut[]) => ok({ items: documents.map((d) => ({ ...d, predicted_type: null })), total: documents.length });
const SAMPLES = ["invoice-digital.pdf", "correspondence-letter.pdf", "application-scan.png"];

function show(api: MockApi, doc: DocumentOut, result: Results = results({ document: doc })) {
    api.on("GET /documents/doc-1", ok({ document: doc, run: result.run, stages: [], prediction: result.prediction }))
        .on("GET /documents/doc-1/results", ok(result)).on("GET /documents/doc-1/pages", ok([]));
}

test("each uploaded file gets its own answer", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    const answers = [
        ok({ document: document({ id: "new" }) }),
        problem(409, "This document was already uploaded", "conflict", { existing_document_id: "old" }),
        problem(422, "The file is damaged", "invalid_file"),
    ];
    api.on("GET /documents", listed()).on("POST /documents", () => answers.shift()!);
    await page.goto("/documents");
    await expect(page.getByText("No documents yet.")).toBeVisible();
    await page.getByTestId("upload-input").setInputFiles(SAMPLES.map((name) => `../../samples/${name}`));
    const alerts = page.getByRole("alert");
    await expect(alerts).toHaveText([/^invoice-digital.pdf: accepted for processing/, /^correspondence-letter.pdf: already uploaded/, /^application-scan.png: The file is damaged/]);
    await expect(alerts.nth(0).getByRole("link")).toHaveAttribute("href", "/documents/new");
    await expect(alerts.nth(1).getByRole("link")).toHaveAttribute("href", "/documents/old");
    await expect(alerts.nth(2).getByRole("link")).toHaveCount(0);
});

test("the list follows a document until it is processed", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", listed(document({ status: "OCR_RUNNING" })));
    await page.goto("/documents");
    await expect(page.getByTestId("status-chip")).toHaveText("ocr running");
    await expect(page.getByTestId("upload-input")).toHaveCount(0); // readers can't upload
    api.on("GET /documents", listed(document({ status: "IN_REVIEW" })));
    await expect(page.getByTestId("status-chip")).toHaveText("in review");
});

test("a search match is shown as text, never as HTML", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", listed())
        .on("POST /documents/search", ok({ items: [{ document: document(), page_number: 2, snippet: "<img src=x onerror=alert(1)> <<Total>> 5", rank: 1, in_filename: false, fields: [] }], total: 1 }));
    await page.goto("/documents");
    await page.getByLabel(/^Search in text/).fill(" total & tax ");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByText("<img src=x onerror=alert(1)>")).toBeVisible();
    await expect(page.locator("mark")).toHaveText("Total");
    await expect(page.locator("main img")).toHaveCount(0);
    const [sent] = api.sent("POST /documents/search");
    expect(sent.body).toEqual({ q: "total & tax", limit: 25, offset: 0 });
    expect([...sent.query]).toEqual([]); // addresses end up in logs
    expect(new URL(page.url()).search).toBe("");
});

test("a search result says where the match is", async ({ page, api, signIn }) => {
    await signIn("reader");
    const hit = { document: document(), page_number: 2, snippet: "", rank: 0, in_filename: false, fields: [] };
    api.on("GET /documents", listed()).on("POST /documents/search", ok({ items: [
        { ...hit, fields: [{ name: "invoice_number", value: "INV/2023/255468" }, { name: "subject", value: "<b>Reminder</b>" }], snippet: "No <<255468>>" },
        { ...hit, page_number: null, in_filename: true },
    ], total: 2 }));
    await page.goto("/documents");
    await page.getByLabel(/^Search in text/).fill("255468");
    await page.getByRole("button", { name: "Search" }).click();
    const [both, name] = [page.getByRole("row").nth(1).getByRole("cell"), page.getByRole("row").nth(2).getByRole("cell")];
    await expect(both.nth(1)).toHaveText("2");
    await expect(both.nth(2)).toHaveText("invoice number: INV/2023/255468subject: <b>Reminder</b>No 255468");
    await expect(name.nth(1)).toHaveText("–");
    await expect(name.nth(2)).toHaveText("file name");
});

test("a search that is too short says so instead of showing older matches", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", listed())
        .on("POST /documents/search", ok({ items: [{ document: document(), page_number: 1, snippet: "<<Total>> 5", rank: 1, in_filename: false, fields: [] }], total: 1 }));
    await page.goto("/documents");
    for (const [query, shown] of [["total", "Total 5"], ["t", "Type at least two characters."]]) {
        await page.getByLabel(/^Search in text/).fill(query);
        await page.getByRole("button", { name: "Search" }).click();
        await expect(page.getByRole("cell").last()).toHaveText(shown);
    }
    expect(api.sent("POST /documents/search")).toHaveLength(1);
});

test("the list goes back when its last page has disappeared", async ({ page, api, signIn }) => {
    await signIn("reader");
    let total = 26;
    api.on("GET /documents", (request) => {
        const offset = Number(new URL(request.url()).searchParams.get("offset"));
        return ok({ items: offset < total ? [{ ...document({ id: `doc-${offset}`, filename: `from-${offset}.pdf` }), predicted_type: null }] : [], total });
    });
    await page.goto("/documents");
    await expect(page.getByText("from-0.pdf")).toBeVisible();
    total = 25; // a document is deleted meanwhile
    await page.getByRole("button", { name: "Go to next page" }).click();
    await expect.poll(() => api.sent("GET /documents").map((c) => c.query.get("offset"))).toContain("25");
    await expect(page.getByText("from-0.pdf")).toBeVisible();
    // The total is the one the first page was loaded with, until the list refreshes itself.
    await expect(page.getByTestId("documents-pagination")).toContainText("1–25 of");
});

test("an older approval isn't mistaken for the values on the screen", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    const doc = document({ current_run_id: "run-2" });
    const second = run({ id: "run-2", run_number: 2, trigger: "reprocess" });
    show(api, doc, results({ document: doc, run: second, fields: [field("iban")], approved: approved({ provenance: { run_id: "run-1" } }) }));
    await page.goto("/documents/doc-1");
    await expect(page.getByRole("alert")).toContainText("The values above aren't approved.");

    show(api, doc, results({ document: doc, run: second, fields: [field("iban")], approved: approved({ provenance: { run_id: "run-2" } }) }));
    await page.reload();
    await expect(page.getByRole("alert")).toContainText("Approved by reviewer@aurora.example (human)");
});

test("a field without a value has no page, also when its label was found", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    show(api, document(), results({ fields: [
        field("start_date", { page_number: 1 }),
        field("end_date", { value: null, raw_value: null, confidence: null, page_number: 2, review_reasons: [reason("field_likely_missed")] }),
    ] }));
    await page.goto("/documents/doc-1");
    // The row is named by the field's label, then its machine name.
    const cell = (name: string) => page.getByRole("row", { name: new RegExp(name) }).getByRole("cell").nth(3);
    await expect(cell("start_date")).toHaveText("1");
    await expect(cell("end_date")).toHaveText("–");
    await expect(page.getByText("field likely missed")).toBeVisible();
});

test("a failed document says why", async ({ page, api, signIn }) => {
    await signIn("reader");
    show(api, document({ status: "FAILED", failure_reason: "ocr failed after 3 attempt(s): no text" }));
    await page.goto("/documents/doc-1");
    await expect(page.getByRole("alert")).toHaveText("ocr failed after 3 attempt(s): no text");
});

test("each role gets only its own actions", async ({ page, api, signIn }) => {
    show(api, document());
    const actions = page.locator("main").getByRole("button").or(page.getByRole("link", { name: "Open review" }));
    await signIn("reader");
    await page.goto("/documents/doc-1");
    await expect(actions).toHaveText(["Download original"]);
    await signIn("reviewer");
    await page.reload();
    await expect(actions).toHaveText(["Open review", "Download original", "Reprocess"]);
    await signIn("admin");
    await page.reload();
    await expect(actions).toHaveText(["Open review", "Download original", "Reprocess", "Delete"]);
});

test("deleting needs a reason, which reaches the API unchanged", async ({ page, api, signIn }) => {
    await signIn("admin");
    show(api, document());
    api.on("POST /documents/doc-1/delete", ok({})).on("GET /documents", listed());
    await page.goto("/documents/doc-1");
    await page.getByRole("button", { name: "Delete" }).click();
    const confirm = page.getByRole("dialog").getByRole("button", { name: "Delete" });
    await expect(confirm).toBeDisabled();
    await page.getByLabel(/^Reason/).fill("wrong file & group?");
    await confirm.click();
    await expect(page).toHaveURL(/\/documents$/);
    const [sent] = api.sent("POST /documents/doc-1/delete");
    expect(sent.body).toEqual({ reason: "wrong file & group?" });
    expect([...sent.query]).toEqual([]);
});

test("a failed download is reported", async ({ page, api, signIn }) => {
    await signIn("reader");
    show(api, document());
    api.on("GET /documents/doc-1/content", problem(503, "Document storage is temporarily unavailable"));
    await page.goto("/documents/doc-1");
    await page.getByRole("button", { name: "Download original" }).click();
    await expect(page.getByRole("alert")).toHaveText("Document storage is temporarily unavailable");
});

for (const [tab, path] of [["Extracted data", "results"], ["Pages", "pages"], ["History & audit", "history"]]) {
    test(`the tab "${tab}" reports that it can't be loaded`, async ({ page, api, signIn }) => {
        await signIn("reader");
        show(api, document());
        api.on(`GET /documents/doc-1/${path}`, problem(422, "Not available now"));
        await page.goto("/documents/doc-1");
        await page.getByRole("tab", { name: tab }).click();
        await expect(page.getByRole("alert")).toHaveText("Not available now");
    });
}

test("a cut-off snippet loses none of its text", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", listed()).on("POST /documents/search", ok({ items: [
        { document: document(), page_number: 1, snippet: "<<Total\ndue>> then <<unfinished", rank: 1, in_filename: false, fields: [] }], total: 1 }));
    await page.goto("/documents");
    await page.getByLabel(/^Search in text/).fill("total");
    await page.getByRole("button", { name: "Search" }).click();
    await expect(page.getByRole("cell").last()).toHaveText("Total due then <<unfinished");
    await expect(page.locator("mark")).toHaveText(["Total due"]);
});

test("uploading stops when the session has ended", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    api.on("GET /documents", listed()).on("POST /documents", problem(401, "Token expired", "unauthenticated"));
    await page.goto("/documents");
    await page.getByTestId("upload-input").setInputFiles(SAMPLES.map((name) => `../../samples/${name}`));
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(api.sent("POST /documents")).toHaveLength(1);
});

test("files dropped during an upload are not sent on top of it", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    let answer = () => {};
    const held = new Promise<void>((resolve) => { answer = resolve; });
    api.on("GET /documents", listed()).on("POST /documents", async () => { await held; return ok({ document: document({ id: "new" }) }); });
    await page.goto("/documents");
    const drop = () => page.getByText(/^Drop PDF/).evaluate((zone) => {
        const data = new DataTransfer();
        data.items.add(new File(["x"], "dropped.pdf"));
        zone.dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
    });
    await drop();
    await expect.poll(() => api.sent("POST /documents").length).toBe(1);
    await drop();
    answer();
    await expect(page.getByRole("alert")).toHaveText(/^dropped.pdf: accepted/);
    expect(api.sent("POST /documents")).toHaveLength(1);
});

test("a deleted document is gone from the list at once", async ({ page, api, signIn }) => {
    await signIn("admin");
    show(api, document());
    api.on("GET /documents", listed(document()));
    await page.goto("/documents");
    await page.getByRole("link", { name: "invoice.pdf" }).click();
    api.on("POST /documents/doc-1/delete", ok({})).on("GET /documents", listed());
    await page.getByRole("button", { name: "Delete" }).click();
    await page.getByLabel(/^Reason/).fill("wrong file");
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect(page.getByText("No documents yet.")).toBeVisible({ timeout: 3_000 }); // the list asks again after 15 s
});
