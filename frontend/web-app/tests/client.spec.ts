import { expect, test } from "@playwright/test";
import { ApiError, errorMessage, isNotFound } from "../src/api/client";

test("an error message names what it is about", () => {
    const message = (details: Record<string, unknown>) => errorMessage(new ApiError(409, "invalid_state", "Not possible", details));
    expect(message({})).toBe("Not possible");
    expect(message({ fields: ["iban", "total_amount"] })).toBe("Not possible (iban; total_amount)");
    expect(message({ failed: ["test_ece"] })).toBe("Not possible (test_ece)");
    expect(message({ allowed: ["invoice", "contract"] })).toBe("Not possible (allowed are invoice, contract)");
    expect(message({ errors: [{ field: "iban", message: "wrong checksum" }, { loc: ["body", "reason"], msg: "too short" }] }))
        .toBe("Not possible (iban: wrong checksum; reason: too short)");
    expect(message({ sha256: "not for the user" })).toBe("Not possible");
});

test("a missing permission is explained without its internal name", () => {
    expect(errorMessage(new ApiError(403, "forbidden", "Forbidden", { permission: "models:manage" }))).toBe("Your role doesn't allow this.");
});

test("other errors are shown as they are", () => {
    expect(errorMessage(new TypeError("Failed to fetch"))).toBe("Failed to fetch");
    expect(errorMessage("text")).toBe("text");
});

test("a wrong address counts as not found, a broken server doesn't", () => {
    expect(isNotFound(new ApiError(404, "not_found", ""))).toBe(true);
    expect(isNotFound(new ApiError(422, "request_validation_failed", ""))).toBe(true);
    expect(isNotFound(new ApiError(503, "database_unavailable", ""))).toBe(false);
    expect(isNotFound(new Error("404"))).toBe(false);
});
