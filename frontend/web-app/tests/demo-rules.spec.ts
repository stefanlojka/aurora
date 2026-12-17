import cases from "../demo/rules-cases.json" with { type: "json" };
import recording from "../demo/recording/recording.json" with { type: "json" };
import { Refused, normalizeInput, validate } from "../demo/rules";
import type { FieldSpec } from "../src/api/types";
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
