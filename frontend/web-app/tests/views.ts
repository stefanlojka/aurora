import type { Page } from "@playwright/test";
import type { AuditEvent, DocumentDetail, FailedRun, History, Overview, ReviewQueue, SearchHit, Stage } from "../src/api/types";
import { document, field, model, page as documentPage, prediction, reason, results, run } from "./data";
import { expect, image, ok, user, type MockApi } from "./mock-api";

// Every view behind the sign-in, filled with invented data of a realistic length.

const at = "2026-12-01T08:00:00Z";
const low = [reason("low_confidence", "Below the threshold")];
const doc = document({ filename: "invoice_nordic_example_supplies_2026-11.pdf" });
const listed = { ...doc, predicted_type: "contract" };
const current = run({
    routing: { decision: "review_required", review_required: true, document_reasons: [], field_reasons: {}, classification_threshold: 0.6, field_threshold: 0.5 },
});

function stage(name: string, change: Partial<Stage> = {}): Stage {
    return {
        stage: name, status: "succeeded", attempts: 1, max_attempts: 3, engine: "tesseract", error: null, duration_ms: 1234,
        started_at: at, finished_at: at, ...change,
    } as Stage;
}

const event: AuditEvent = {
    id: 1, occurred_at: at, actor_type: "user", actor_label: "finance.reviewer@aurora.example", action: "review.field_confirmed",
    resource_type: "document", resource_id: "doc-1", outcome: "success", details: { field: "iban", run_id: "0b5c6a52-1111-4222-8333-444455556666" },
    request_id: "abcdef1234",
};

const overview: Overview = {
    documents_by_status: { IN_REVIEW: 12, APPROVED: 80, FAILED: 1 }, uploaded_last_24h: 4,
    predictions_by_model: [{ model_name: "document-classifier", model_version: "1.1.6", count: 93, avg_confidence: 0.93, avg_latency_ms: 4.2 }],
    routing: { review_required: 20, auto_approved: 73 },
    stages: [{ stage: "inference", status: "succeeded", count: 93, avg_duration_ms: 1500, attempts: 94 }],
    field_review_status: { pending: 40, confirmed: 200 }, oldest_pending_age_s: null,
};

const fields = [
    field("invoice_number", { value: "INV-2026-00117", required: true }), field("vendor_name", { value: "Nordic Example Supplies AB" }),
    field("iban", { value: "SE4550000000058398257466", review_reasons: low, confidence: 0.31 }),
];

/** Answers for all views, as an administrator sees them. */
export function showEverything(api: MockApi) {
    const detail: DocumentDetail = { document: doc, run: current, stages: [stage("ocr"), stage("inference")], prediction };
    const history: History = { runs: [current], stages: { "run-1": detail.stages }, events: [event], decisions: [] };
    const hit: SearchHit = { document: doc, page_number: 1, snippet: "Total <<amount>> due", rank: 1, in_filename: true, fields: [{ name: "iban", value: "SE4550000000058398257466" }] };
    const queue: ReviewQueue = {
        items: [{
            document: doc, predicted_type: "invoice", confidence: 0.91, review_required: true, reason_count: 2, document_reasons: low,
            fields_flagged: ["iban", "total_amount"],
        }],
        total: 1,
    };
    const failed: FailedRun = { document: doc, run: run({ status: "failed", error: "The PDF is damaged" }), stages: [stage("ocr", { status: "failed" })] };
    api.on("GET /overview", ok(overview))
        .on("GET /documents", ok({ items: [listed], total: 1093 })).on("POST /documents/search", ok({ items: [hit], total: 1 }))
        .on("GET /documents/doc-1", ok(detail)).on("GET /documents/doc-1/results", ok(results({ document: doc, run: current, fields })))
        .on("GET /documents/doc-1/pages", ok([documentPage(1), documentPage(2)])).on("GET /documents/doc-1/history", ok(history))
        .on("GET /documents/doc-1/pages/1/image", image).on("GET /documents/doc-1/pages/2/image", image)
        .on("GET /document-types", ok({ invoice: [], contract: [] })).on("GET /review/queue", ok(queue))
        .on("GET /models", ok([model("1.1.6", { stage: "production", promoted_at: at, promoted_by: "admin@aurora.example" }), model("1.1.5")]))
        .on("GET /admin/audit-events", ok([event])).on("GET /admin/failed-runs", ok([failed]))
        .on("GET /admin/users", ok([user("admin"), user("integration")]));
}

/** Name, address, the tab to open, and a text that shows the view has its data. */
export const VIEWS: { name: string; path: string; tab?: string; shows: string }[] = [
    { name: "overview", path: "/", shows: "document-classifier 1.1.6" },
    { name: "documents", path: "/documents", shows: doc.filename },
    { name: "extracted data", path: "/documents/doc-1", shows: "SE4550000000058398257466" },
    { name: "pages", path: "/documents/doc-1", tab: "Pages", shows: "Text of page 2" },
    { name: "history", path: "/documents/doc-1", tab: "History & audit", shows: "review.field_confirmed" },
    { name: "review queue", path: "/review", shows: doc.filename },
    { name: "review", path: "/review/doc-1", shows: "SE4550000000058398257466" },
    { name: "models", path: "/models", shows: "1.1.5" },
    { name: "audit log", path: "/admin", shows: "review.field_confirmed" },
    { name: "failed runs", path: "/admin", tab: "Failed runs", shows: "The PDF is damaged" },
    { name: "users", path: "/admin", tab: "Users & API keys", shows: "integration@aurora.example" },
];

/** How far a list reaches beyond its frame, in pixels: what could only be seen by scrolling sideways. */
export const hiddenPart = (page: Page) => page.locator(".MuiTableContainer-root").evaluate((frame) => frame.scrollWidth - frame.clientWidth);

export async function openView(page: Page, view: (typeof VIEWS)[number]) {
    await page.goto(view.path);
    if (view.tab) await page.getByRole("tab", { name: view.tab }).click();
    await expect(page.getByText(view.shows).first()).toBeVisible();
}

/** How far the page reaches beyond the window, in pixels. */
export const tooWide = (page: Page) => page.evaluate(() => window.document.documentElement.scrollWidth - window.document.documentElement.clientWidth);
