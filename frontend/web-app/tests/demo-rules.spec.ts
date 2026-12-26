import cases from "../demo/rules-cases.json" with { type: "json" };
import recording from "../demo/recording/recording.json" with { type: "json" };
import { Refused, normalizeInput, validate } from "../demo/rules";
import { DemoServer, type Recording } from "../demo/server";
import type { Approved, FieldSpec, Results, ReviewDecision, Suggestion, Suggestions } from "../src/api/types";
import { expect, test } from "@playwright/test";

// tests/unit/test_demo_rules.py checks the same cases against the server's own code.
test("the demo takes and refuses a reviewer's values as the server does", () => {
    for (const { type, typed, value, refused } of cases.inputs) {
        const answer = () => {
            try {
                return { value: normalizeInput(type, typed) };
            } catch (err) {
                if (err instanceof Refused) return { refused: err.message };
                throw err;
            }
        };
        expect(answer(), `${type} ${JSON.stringify(typed)}`).toEqual(value === undefined ? { refused } : { value });
    }
});

test("the demo checks a document's values as the server does", () => {
    const types = recording.document_types as Record<string, FieldSpec[]>;
    for (const { type, values, outcomes } of cases.documents) {
        const found = validate(type, types[type], values as Record<string, string | null>, cases.today);
        expect(found.map((o) => [o.rule_id, o.field_name, o.passed, o.severity, o.message]), JSON.stringify(values)).toEqual(outcomes);
    }
});

test("a changed type gives the recorded fields, and changing it back the first ones", () => {
    const rec = recording as unknown as Recording;
    const demo = new DemoServer(rec);
    for (const { results: first, readings } of rec.documents) {
        const at = `/documents/${first.document.id}`;
        const resultsAs = (document_type: string) => {
            expect(demo.answer("POST", `${at}/review/classification`, { document_type }).status).toBe(200);
            return demo.answer("GET", `${at}/results`).body as Results;
        };
        for (const [type, reading] of Object.entries(readings)) {
            const { fields, validation, run } = resultsAs(type);
            expect({ fields, validation, routing: run!.routing }, `${first.document.filename} as ${type}`).toEqual(reading);
        }
        const { fields, validation, run } = resultsAs(first.prediction!.label);
        expect({ fields, validation }).toEqual({ fields: first.fields, validation: first.validation });
        expect(run!.routing).toEqual({ ...first.run!.routing, review_required: true });
    }
});

test("a field the visitor has decided keeps its decision when the type changes", () => {
    const rec = recording as unknown as Recording;
    const demo = new DemoServer(rec);
    const { document, fields } = rec.documents.find((d) => d.results.document.filename === "invoice-invalid-iban.pdf")!.results;
    const review = (name: string, body: Record<string, unknown>) =>
        expect(demo.answer("POST", `/documents/${document.id}/review/fields/${fields.find((f) => f.name === name)!.id}`, body).status).toBe(200);
    review("total_amount", { action: "correct", value: "12.50" });
    review("iban", { action: "reject" });
    demo.answer("POST", `/documents/${document.id}/review/classification`, { document_type: "receipt" });
    const after = (demo.answer("GET", `/documents/${document.id}/results`).body as Results).fields;
    expect(after.map((f) => f.name).sort()).toEqual(["currency", "receipt_date", "total_amount", "vendor_name"]);
    expect(after.filter((f) => f.status !== "pending").map((f) => [f.name, f.status, f.final_value])).toEqual([["total_amount", "corrected", "12.50"]]);
});

// The rules of backend/app/workflows/suggestions.py and review.py, with an answer of its own.
const plain = (name: string, value: string, more: Partial<Suggestion> = {}): Suggestion => ({ field: name, value, page: 1, other: null, doubt: null, printed: null, ...more });

function asking(first: { document_type: string | null; items: Suggestion[] }, later: Record<string, Suggestion[]> = {}) {
    const rec = structuredClone(recording) as unknown as Recording;
    const d = rec.documents.find((x) => x.results.document.filename === "receipt-swedish-scan.png")!;
    const names = d.results.fields.map((f) => f.name);
    rec.language_model = { model: "m", service: "llm.example", external: true, recorded_on: "2026-01-01" };
    d.suggestions = {
        first: { asked: ["document_type", ...names], ...first },
        later: Object.fromEntries(Object.entries(later).map(([type, items]) => [type, { asked: items.map((i) => i.field), document_type: null, items }])),
    };
    let now = Date.parse("2026-01-02T00:00:00Z");
    const demo = new DemoServer(rec, () => new Date(now));
    const at = `/documents/${d.results.document.id}`;
    const get = () => demo.answer("GET", `${at}/review/suggestions`).body as Suggestions;
    const results = () => demo.answer("GET", `${at}/results`).body as Results;
    return {
        get, results, wait: () => { now += 2000; },
        ask: () => demo.answer("POST", `${at}/review/suggestions`),
        type: (document_type: string) => demo.answer("POST", `${at}/review/classification`, { document_type }),
        decide: (name: string, body: Record<string, unknown>) => demo.answer("POST", `${at}/review/fields/${results().fields.find((f) => f.name === name)!.id}`, body),
        approve: () => demo.answer("POST", `${at}/review/approve`),
        decisions: () => (demo.answer("GET", `${at}/history`).body as { decisions: ReviewDecision[] }).decisions,
    };
}

test("nothing is suggested before the visitor asks, and the answer takes a moment", () => {
    const demo = asking({ document_type: "invoice", items: [plain("invoice_number", "A-1")] });
    expect(demo.get()).toMatchObject({ available: true, status: "none", items: [], document_type: null });
    expect(demo.ask()).toMatchObject({ status: 200, body: { status: "waiting", items: [] } });
    demo.wait();
    expect(demo.get()).toMatchObject({ status: "ready", type_open: false, items: [{ field: "invoice_number" }] });
    expect(demo.results().fields.find((f) => f.name === "invoice_number")!.value).toBeNull();
});

test("a type the model names is taken over, and its values can be asked for then", () => {
    const demo = asking({ document_type: "receipt", items: [] }, { receipt: [plain("vendor_name", "Angsladans", { other: "Ängsladans", doubt: "lost_marks" })], invoice: [] });
    demo.ask();
    demo.wait();
    expect(demo.get()).toMatchObject({ document_type: "receipt", type_open: true });
    expect(demo.type("receipt").status).toBe(200);
    expect(demo.decisions().at(-1)).toMatchObject({ action: "reclassify", after: { document_type: "receipt", suggested_by: "m" } });
    expect(demo.get()).toMatchObject({ status: "none", asked: ["vendor_name"] });
    demo.ask();
    demo.wait();
    for (const f of demo.results().fields.filter((x) => x.name !== "vendor_name")) demo.decide(f.name, f.value ? { action: "confirm" } : { action: "reject" });
    expect(demo.approve()).toMatchObject({ status: 409 });
    demo.decide("vendor_name", { action: "correct", value: "Ängsladans" });
    expect(demo.decisions().at(-1)!.after).toEqual({ value: "Ängsladans", status: "corrected", suggested_by: "m" });
    const approved = demo.approve();
    expect(approved.status).toBe(200);
    expect((approved.body as Approved).provenance).toMatchObject({ type_suggested_by: "m", fields: { vendor_name: { suggested_by: "m" } } });
});

test("the visitor keeps the type against the model, and what is typed by hand isn't the model's", () => {
    const demo = asking({ document_type: "receipt", items: [] }, { invoice: [plain("invoice_date", "2026-05-03", { other: "2026-03-05", doubt: "date_order", printed: "03/05/2026" })] });
    expect(demo.type("invoice").status).toBe(422); // nothing to decide about yet
    demo.ask();
    demo.wait();
    expect(demo.approve().status).toBe(409);
    expect(demo.type("invoice").status).toBe(200);
    expect(demo.decisions().at(-1)).toMatchObject({ action: "confirm_type", after: { document_type: "invoice" } });
    expect(demo.get()).toMatchObject({ status: "none", asked: ["invoice_date"], type_open: false });
    demo.ask();
    demo.wait();
    demo.decide("invoice_date", { action: "correct", value: "2026-03-06" });
    expect(demo.decisions().at(-1)!.after).toEqual({ value: "2026-03-06", status: "corrected" });
    expect(demo.get().items).toEqual([]);
});

test("a type nobody asked the model about gets no suggestions", () => {
    const demo = asking({ document_type: "invoice", items: [] });
    demo.type("contract");
    expect(demo.get().available).toBe(false);
    expect(demo.ask().status).toBe(409);
});
