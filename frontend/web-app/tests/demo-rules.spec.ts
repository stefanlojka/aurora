import cases from "../demo/rules-cases.json" with { type: "json" };
import recording from "../demo/recording/recording.json" with { type: "json" };
import { Refused, normalizeInput, validate } from "../demo/rules";
import { DemoServer, type Recording } from "../demo/server";
import type { FieldSpec, Results } from "../src/api/types";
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
