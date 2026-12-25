import type { Page } from "@playwright/test";
import type { Field, Suggestions } from "../src/api/types";
import { document, field, page as documentPage, reason, results } from "./data";
import { expect, image, NO_SUGGESTIONS, ok, problem, test, type MockApi } from "./mock-api";

const DOC = "/documents/doc-1";
const ASK = `POST ${DOC}/review/suggestions`;
const missing = [reason("field_missing", "Not found")];
const offer: Suggestions = { ...NO_SUGGESTIONS, available: true, model: "test-model", service: "llm.example", external: true, asked: ["number"] };

async function open(page: Page, api: MockApi, fields: () => Field[], suggestions: () => Suggestions) {
    api.on(`GET ${DOC}/results`, () => ok(results({ fields: fields() })))
        .on(`GET ${DOC}/review/suggestions`, () => ok(suggestions()))
        .on(`GET ${DOC}/pages`, ok([documentPage(1), documentPage(2)]))
        .on("GET /document-types", ok({ invoice: [], contract: [] }))
        .on(`GET ${DOC}/pages/1/image`, image).on(`GET ${DOC}/pages/2/image`, image);
    await page.goto("/review/doc-1");
    await expect(page.getByRole("heading", { name: /^Review: / })).toBeVisible();
}

test.beforeEach(({ signIn }) => signIn("reviewer"));

test("without a language model nothing about it is shown", async ({ page, api }) => {
    await open(page, api, () => [field("number", { value: null, review_reasons: missing })], () => NO_SUGGESTIONS);
    await expect(page.getByTestId("field-number")).toBeVisible();
    await expect(page.getByRole("region", { name: "Suggestions" })).toHaveCount(0);
});

test("nothing is sent before the reviewer asks, and the screen says where the text goes", async ({ page, api }) => {
    let state = offer;
    let number = field("number", { value: null, page_number: null, bboxes: null, review_reasons: missing });
    await open(page, api, () => [number], () => state);
    const panel = page.getByRole("region", { name: "Suggestions" });
    await expect(panel).toContainText("whole text is sent to llm.example, a service outside this computer");
    expect(api.sent(ASK)).toEqual([]);

    api.on(ASK, () => { state = { ...offer, status: "waiting" }; return { status: 202, body: state }; });
    await panel.getByRole("button", { name: "Suggest values" }).click();
    await expect(panel).toContainText("Waiting for test-model");
    expect(api.sent(ASK)).toHaveLength(1);

    state = { ...offer, status: "ready", items: [{ field: "number", value: "A-17", page: 2 }] };
    await expect(panel).toContainText("1 suggestion(s) need your decision");
    const card = page.getByTestId("field-number");
    await expect(card).toContainText("not found"); // the suggestion isn't the value
    await expect(card).toContainText("Language model suggests A-17 (p. 2)");
    await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();

    api.on(`POST ${DOC}/review/fields/field-number`, () => {
        number = { ...number, status: "corrected", final_value: "A-17" };
        state = { ...state, items: [] };
        return ok();
    });
    await page.getByRole("button", { name: "use suggestion for number" }).click();
    await expect(card).toContainText("corrected");
    await expect(page.getByTestId("suggestion-number")).toHaveCount(0);
    expect(api.sent(`POST ${DOC}/review/fields/field-number`)[0].body).toEqual({ action: "correct", value: "A-17" });
    await expect(page.getByRole("button", { name: "Approve" })).toBeEnabled();
});

test("a suggestion against an unflagged value needs a decision, and the value can be kept", async ({ page, api }) => {
    let total = field("total", { value: "100.00" });
    const state = () => ({ ...offer, status: "ready" as const, items: total.status === "pending" ? [{ field: "total", value: "80.00", page: 1 }] : [] });
    await open(page, api, () => [total], state);
    await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
    await expect(page.getByText("1 field(s) still need a decision")).toBeVisible();
    api.on(`POST ${DOC}/review/fields/field-total`, () => { total = { ...total, status: "confirmed", final_value: "100.00" }; return ok(); });
    await page.getByRole("button", { name: "confirm total" }).click();
    await expect(page.getByRole("button", { name: "Approve" })).toBeEnabled();
});

test("a failure says why, and the reviewer can ask again", async ({ page, api }) => {
    await open(page, api, () => [field("number", { value: null, review_reasons: missing })],
        () => ({ ...offer, external: false, service: "localhost", status: "failed", error: "the language model answered with status 401" }));
    const panel = page.getByRole("region", { name: "Suggestions" });
    await expect(panel).toContainText("status 401");
    await expect(panel).toContainText("localhost on this computer");
    api.on(ASK, problem(409, "Documents of this group may not be sent to a language model"));
    await panel.getByRole("button", { name: "Ask again" }).click();
    await expect(page.getByRole("alert")).toContainText("may not be sent");
});

test("on a phone the suggestion and its button are inside the field's card", async ({ page, api }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, api, () => [field("number", { value: null, review_reasons: missing })],
        () => ({ ...offer, status: "ready", items: [{ field: "number", value: "A-17", page: 1 }] }));
    const use = page.getByTestId("field-number").getByRole("button", { name: "use suggestion for number" });
    await use.scrollIntoViewIfNeeded();
    expect((await use.boundingBox())!.height).toBeGreaterThanOrEqual(44);
});

test("another type is suggested, and the reviewer takes it over", async ({ page, api }) => {
    let type: string | null = null;
    let state: Suggestions = { ...offer, asked: ["document_type", "number"] };
    await open(page, api, () => [field("number")], () => state);
    api.on(`GET ${DOC}/results`, () => ok(results({ document: document({ document_type: type }), fields: [field("number")] })));
    const panel = page.getByRole("region", { name: "Suggestions" });
    await expect(panel).toContainText("can suggest the document type and values for 1 field(s)");

    api.on(ASK, () => { state = { ...state, status: "ready", document_type: "contract", type_open: true }; return { status: 202, body: state }; });
    await panel.getByRole("button", { name: "Suggest type and values" }).click();
    await expect(page.getByTestId("suggestion-type")).toContainText("Language model suggests Contract");
    await expect(panel).toContainText("Decide about the document type first");
    await expect(page.getByLabel("Document type")).toHaveText("Invoice"); // the suggestion isn't the type
    await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
    await expect(page.getByText("The document type still needs a decision")).toBeVisible();

    api.on(`POST ${DOC}/review/classification`, () => { type = "contract"; state = { ...offer, asked: ["number"] }; return ok(document({ document_type: type })); });
    await page.getByRole("button", { name: "use suggested type" }).click();
    await expect(page.getByLabel("Document type")).toHaveText("Contract");
    await expect(page.getByTestId("suggestion-type")).toHaveCount(0);
    await expect(panel.getByRole("button", { name: "Suggest values" })).toBeVisible(); // now for the new type
    expect(api.sent(`POST ${DOC}/review/classification`).map((c) => c.body)).toEqual([{ document_type: "contract" }]);
});

test("the reviewer keeps the type, and can then ask for its values", async ({ page, api }) => {
    let state: Suggestions = { ...offer, status: "ready", asked: ["document_type"], document_type: "contract", type_open: true };
    await open(page, api, () => [field("number")], () => state);
    api.on(`POST ${DOC}/review/classification`, () => { state = offer; return ok(document()); });
    await page.getByRole("button", { name: "Keep Invoice" }).click();
    await expect(page.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(api.sent(`POST ${DOC}/review/classification`).map((c) => c.body)).toEqual([{ document_type: "invoice" }]);
    await expect(page.getByRole("button", { name: "Suggest values" })).toBeVisible();
});

test("the same type isn't a decision", async ({ page, api }) => {
    await open(page, api, () => [field("number")], () => ({ ...offer, status: "ready", asked: ["document_type"], document_type: "invoice" }));
    await expect(page.getByText("The language model names the same type.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toBeEnabled();
});
