import { model } from "./data";
import { expect, ok, problem, test, user } from "./mock-api";

test("only a version that passes its quality gates can be promoted", async ({ page, api, signIn }) => {
    await signIn("admin");
    api.on("GET /models", ok([
        model("1.1.5", { stage: "production", promoted_at: "2026-12-12T08:00:00Z", promoted_by: "system" }),
        model("1.2.0"),
        model("0.9.0", { quality_gates: { passed: false, failed: ["test_macro_f1"] } }),
    ])).on("POST /models/model-1.2.0/promote", problem(409, "Quality gates failed", "invalid_state", { failed: ["test_ece"] }));
    await page.goto("/models");
    const row = (version: string) => page.getByTestId("models-table").getByRole("row").filter({ hasText: version });
    await expect(row("1.1.5").getByRole("button", { name: "Promote" })).toHaveCount(0);
    await expect(row("0.9.0").getByRole("button", { name: "Promote" })).toBeDisabled();
    // A failed gate shows its readable name; its machine name is the tooltip.
    await expect(row("0.9.0").getByTitle("test_macro_f1")).toHaveText("Macro f1");
    await row("1.2.0").getByRole("button", { name: "Promote" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Promote" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Quality gates failed" })).toHaveText("Quality gates failed (test_ece)");
});

test("a reviewer sees the models but can't change them", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    api.on("GET /models", ok([model("1.2.0")]));
    await page.goto("/models");
    await expect(page.getByRole("button", { name: "Report" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Promote|Roll back/ })).toHaveCount(0);
});

test("a report that can't be loaded is reported", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    api.on("GET /models", ok([model("1.2.0")])).on("GET /models/model-1.2.0", problem(422, "No report now"));
    await page.goto("/models");
    await page.getByRole("button", { name: "Report" }).click();
    await expect(page.getByRole("dialog").getByRole("alert")).toHaveText("No report now");
});

test("a new user's groups are split, and an integration client gets no password", async ({ page, api, signIn }) => {
    await signIn("admin");
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", ok([user("integration")])).on("POST /admin/users", ok(user("integration")));
    await page.goto("/admin");
    await page.getByRole("tab", { name: "Users & API keys" }).click();
    await page.getByLabel("Email").fill("erp@aurora.example");
    await page.getByLabel("Name").fill("ERP");
    await page.getByLabel("Initial password").fill("typed-before-the-role");
    await page.getByLabel("Role").click();
    await page.getByRole("option", { name: "integration" }).click();
    await expect(page.getByLabel("Initial password")).toHaveCount(0);
    await page.getByLabel(/^Groups/).fill("finance, , social-services ");
    await page.getByRole("button", { name: "Create user" }).click();
    await expect(page.getByLabel("Email")).toHaveValue("");
    expect(api.sent("POST /admin/users")[0].body).toEqual({
        email: "erp@aurora.example", display_name: "ERP", role: "integration", access_groups: ["finance", "social-services"], password: null,
    });
});

test("a double click creates one API key, which is shown once", async ({ page, api, signIn }) => {
    let answer = () => {};
    const held = new Promise<void>((resolve) => { answer = resolve; });
    await signIn("admin");
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", ok([user("integration"), user("reader")]))
        .on("POST /admin/users/user-integration/api-keys", async () => { await held; return ok({ api_key: "invented-key" }); });
    await page.goto("/admin");
    await page.getByRole("tab", { name: "Users & API keys" }).click();
    await page.getByRole("button", { name: "New API key" }).dblclick({ delay: 50 }); // the reader has no such button
    answer();
    await expect(page.getByText("invented-key")).toBeVisible();
    await page.getByRole("button", { name: "Close" }).click();
    await expect(page.getByText("invented-key")).toHaveCount(0);
    expect(api.sent("POST /admin/users/user-integration/api-keys")).toHaveLength(1);
});

test("a locked account can be unlocked", async ({ page, api, signIn }) => {
    await signIn("admin");
    let locked: string | null = "2026-12-13T12:00:00Z";
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", () => ok([{ ...user("reader"), locked_until: locked }]))
        .on("POST /admin/users/user-reader/unlock", () => { locked = null; return ok(); });
    await page.goto("/admin");
    await page.getByRole("tab", { name: "Users & API keys" }).click();
    await expect(page.getByText("Locked until 13/12/2026, 12:00:00")).toBeVisible();
    await page.getByRole("button", { name: "Unlock" }).click();
    await expect(page.getByText(/^Locked until/)).toHaveCount(0);
});

test("the model in production says which rules extract the fields", async ({ page, api, signIn }) => {
    await signIn("admin");
    api.on("GET /models", ok([model("1.1.5", { stage: "production", extractor_version: "rules-1.0.0", extractor_in_use: "rules-1.2.0" })]));
    await page.goto("/models");
    await expect(page.getByText("Fields are extracted by rules-1.2.0; this model's extraction F1 was measured with rules-1.0.0")).toBeVisible();
    await page.getByRole("button", { name: "Roll back production" }).click();
    await expect(page.getByRole("dialog")).toContainText("the extraction rules stay as they are");
});

test("a rollback and a promotion are confirmed first", async ({ page, api, signIn }) => {
    await signIn("admin");
    api.on("GET /models", ok([model("1.1.5", { stage: "production" }), model("1.2.0")]))
        .on("POST /models/rollback/document-classifier", ok()).on("POST /models/model-1.2.0/promote", ok());
    await page.goto("/models");
    const dialog = page.getByRole("dialog");
    for (const [open, title, confirm, call] of [
        ["Roll back production", "Roll back document-classifier?", "Roll back", "POST /models/rollback/document-classifier"],
        ["Promote", "Promote document-classifier 1.2.0?", "Promote", "POST /models/model-1.2.0/promote"],
    ]) {
        await page.getByRole("button", { name: open }).click();
        await expect(dialog).toContainText(title);
        await expect(dialog).toContainText("1.1.5");
        await dialog.getByRole("button", { name: "Cancel" }).click();
        await expect(dialog).toHaveCount(0);
        expect(api.sent(call)).toEqual([]);
        await page.getByRole("button", { name: open }).click();
        await dialog.getByRole("button", { name: confirm }).click();
        await expect.poll(() => api.sent(call).length).toBe(1);
        await expect(dialog).toHaveCount(0);
    }
});

test("one of a client's keys is revoked, after a question", async ({ page, api, signIn }) => {
    await signIn("admin");
    const key = (name: string, revoked_at: string | null) => ({ id: name, name, prefix: `${name}1234`, created_at: "2026-12-01T08:00:00Z", last_used_at: null, revoked_at });
    let revoked: string | null = null;
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", ok([user("integration"), user("reader")]))
        .on("GET /admin/users/user-integration/api-keys", () => ok([key("new", null), key("old", revoked)]))
        .on("POST /admin/api-keys/old/revoke", () => { revoked = "2026-12-15T08:00:00Z"; return ok(key("old", revoked)); });
    await page.goto("/admin");
    await page.getByRole("tab", { name: "Users & API keys" }).click();
    await page.getByRole("button", { name: "All keys" }).click(); // one: only integration clients have keys
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "revoke old1234" }).click();
    expect(api.sent("POST /admin/api-keys/old/revoke")).toEqual([]);
    await dialog.getByRole("button", { name: "Revoke for good" }).click();
    await expect(dialog.getByRole("row").filter({ hasText: "old1234" })).toContainText("revoked 15/12/2026");
    await expect(dialog.getByRole("button", { name: "revoke new1234" })).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveCount(0);
});

test("the audit log is read page by page, and an unknown action finds nothing", async ({ page, api, signIn }) => {
    await signIn("admin");
    const event = (id: number) => ({
        id, occurred_at: "2026-12-01T08:00:00Z", actor_type: "user", actor_label: `actor-${id}`, action: "auth.login", resource_type: "user",
        resource_id: null, outcome: "success", details: {}, request_id: null,
    });
    api.on("GET /admin/audit-events", (request) => {
        const query = new URL(request.url()).searchParams;
        const all = query.get("action") ? [] : Array.from({ length: 103 }, (_, i) => event(i));
        const offset = Number(query.get("offset"));
        return ok(all.slice(offset, offset + Number(query.get("limit"))));
    });
    await page.goto("/admin");
    await expect(page.getByText(/^actor-99/)).toBeVisible();
    await page.getByRole("button", { name: "Go to next page" }).click();
    await expect(page.getByText(/^actor-102/)).toBeVisible();
    await expect(page.getByText("101–103 of 103")).toBeVisible();
    await expect(page.getByRole("button", { name: "Go to next page" })).toBeDisabled();
    await page.getByLabel(/^Action/).fill("no.such");
    await page.getByRole("button", { name: "Filter" }).click();
    await expect(page.getByText("No events with the action no.such.")).toBeVisible();
});
