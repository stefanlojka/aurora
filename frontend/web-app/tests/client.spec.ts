import { expect, test } from "@playwright/test";
import { ApiError, api, errorMessage, isNotFound } from "../src/api/client";
import { isOwnPage } from "../src/auth/companySignIn";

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

test("a proxy's own error page, and an answer without content, still say what happened", async () => {
    const answer = (status: number, body: string) => { globalThis.fetch = async () => new Response(body, { status }); };
    (globalThis as { sessionStorage?: unknown }).sessionStorage ??= { getItem: () => null };
    const message = () => api.get("/documents").then(() => "no error", errorMessage);
    answer(413, "<html>too large</html>");
    expect(await message()).toBe("Request failed (HTTP 413)");
    answer(502, "null");
    expect(await message()).toBe("Request failed (HTTP 502)");
});

test("only AURORA's own pages are gone back to after signing in", () => {
    for (const address of ["/", "/documents?from=a-link", "/review/doc-1"]) expect(isOwnPage(address), address).toBe(true);
    for (const address of ["//example.org/login", "/\\example.org", "https://example.org", "javascript:alert(1)", "", "/signed-in?code=x"]) expect(isOwnPage(address), address).toBe(false);
});
