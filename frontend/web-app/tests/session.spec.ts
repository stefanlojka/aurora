import { document } from "./data";
import { expect, ok, problem, test, user } from "./mock-api";
import type { Role } from "../src/api/types";

const empty = ok({ items: [], total: 0 });

test("a wrong password says so and keeps the form", async ({ page, api }) => {
    api.on("POST /auth/token", problem(401, "Invalid email or password", "invalid_credentials"));
    await page.goto("/documents");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("wrong");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("Invalid email or password");
    await expect(page.getByLabel("Email")).toHaveValue("reader@aurora.example");
});

test("signing in opens the page that was asked for", async ({ page, api }) => {
    api.on("POST /auth/token", ok({ access_token: "new-token" })).on("GET /auth/me", ok(user("reader"))).on("GET /documents", empty);
    await page.goto("/documents");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("right");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
    expect(api.sent("POST /auth/token")[0].body).toEqual({ email: "reader@aurora.example", password: "right" });
    expect(await page.evaluate(() => [sessionStorage.length, localStorage.length])).toEqual([1, 0]);
});

const MENUS: [Role, string[]][] = [
    ["reader", ["Overview", "Documents"]],
    ["reviewer", ["Overview", "Documents", "Review queue", "Models"]],
    ["admin", ["Overview", "Documents", "Review queue", "Models", "Administration"]],
];
for (const [role, menu] of MENUS) {
    test(`the menu of a ${role} holds only what the role may open`, async ({ page, api, signIn }) => {
        await signIn(role);
        api.on("GET /documents", empty);
        await page.goto("/documents");
        await expect(page.getByRole("navigation").or(page.getByRole("list")).getByRole("link")).toHaveText(menu);
    });
}

test("a page outside the role is refused without asking the API", async ({ page, api, signIn }) => {
    await signIn("reader");
    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "No access" })).toBeVisible();
    expect(api.calls.map((c) => c.path).filter((p) => p !== "/auth/me")).toEqual([]);
});

test("an expired session leads back to the sign-in page", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    api.on("GET /documents", ok({ items: [{ ...document(), predicted_type: null }], total: 1 }))
        .on("GET /review/queue", problem(401, "Token expired", "unauthorized"));
    await page.goto("/documents");
    await page.getByRole("link", { name: "Review queue" }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
});

test("signing out works in this tab even when the server doesn't answer", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", empty).on("POST /auth/logout", problem(503, "Unavailable"));
    await page.goto("/documents");
    await page.getByRole("button", { name: "sign out", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
});

test("signing out here signs the user's other tabs out, also one that was asleep", async ({ context, page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", empty).on("POST /auth/logout", { status: 204 });
    const awake = await context.newPage();
    const asleep = await context.newPage();
    for (const tab of [awake, asleep]) {
        await tab.route("**/api/**", (route) => api.handle(route));
        await tab.addInitScript(() => { sessionStorage.setItem("aurora.token", "other-tab"); });
    }
    // This one misses the message between tabs, as a discarded tab does.
    await asleep.addInitScript(() => window.addEventListener("storage", (event) => event.stopImmediatePropagation()));
    for (const tab of [page, awake, asleep]) {
        await tab.goto("/documents");
        await expect(tab.getByRole("heading", { name: "Documents" })).toBeVisible();
    }
    await page.getByRole("button", { name: "sign out", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    await expect(awake.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await awake.evaluate(() => sessionStorage.length)).toBe(0);
    expect(api.sent("POST /auth/logout")).toHaveLength(2);

    await expect(asleep.getByRole("heading", { name: "Documents" })).toBeVisible();
    await asleep.evaluate(() => window.document.dispatchEvent(new Event("visibilitychange")));
    await expect(asleep.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(api.sent("POST /auth/logout")).toHaveLength(3);
});

test("a tab that is loaded again after the sign-out shows nothing", async ({ page, api, signIn }) => {
    await signIn("reader");
    await page.addInitScript(() => localStorage.setItem("aurora.signed-out.user-reader", "since this tab signed in"));
    api.on("POST /auth/logout", { status: 204 });
    await page.goto("/documents");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(api.calls.map((c) => c.path)).toEqual(["/auth/me", "/auth/logout", "/auth/options"]);
});

test("another user's sign-out, or an earlier one, ends nothing", async ({ page, api }) => {
    await page.addInitScript(() => localStorage.setItem("aurora.signed-out.user-reader", "before"));
    api.on("POST /auth/token", ok({ access_token: "new-token" })).on("GET /auth/me", ok(user("reader"))).on("GET /documents", empty);
    await page.goto("/documents");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("right");
    await page.getByRole("button", { name: "Sign in" }).click();
    const heading = page.getByRole("heading", { name: "Documents" });
    await expect(heading).toBeVisible();
    await page.evaluate(() => {
        localStorage.setItem("aurora.signed-out.user-admin", "now");
        window.dispatchEvent(new StorageEvent("storage"));
    });
    await page.reload();
    await expect(heading).toBeVisible();
    expect(api.sent("POST /auth/logout")).toEqual([]);
});

test("signing out on all devices says when it failed", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", empty).on("POST /auth/logout-everywhere", problem(503, "The database is unavailable"));
    await page.goto("/documents");
    await page.getByRole("button", { name: "Sign out on all devices" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Sign out everywhere" }).click();
    await expect(dialog.getByRole("alert")).toContainText("The database is unavailable");
    expect(await page.evaluate(() => sessionStorage.length)).toBe(1); // still signed in, like the other devices

    api.on("POST /auth/logout-everywhere", { status: 204 });
    await dialog.getByRole("button", { name: "Sign out everywhere" }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
});

test("a short outage of the API doesn't end the session", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /auth/me", problem(503, "The database is unavailable", "database_unavailable")).on("GET /documents", empty);
    await page.goto("/documents");
    await expect(page.getByRole("alert")).toContainText("The database is unavailable");
    expect(await page.evaluate(() => sessionStorage.getItem("aurora.token"))).toBe("test-token");
    api.on("GET /auth/me", ok(user("reader")));
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
});

test("a session that ends while the sign-in page is loading doesn't leave it waiting", async ({ page, api, signIn }) => {
    let answer = () => {};
    const held = new Promise<void>((resolve) => { answer = resolve; });
    await signIn("reader");
    await page.addInitScript(() => localStorage.setItem("aurora.signed-out.user-reader", "since this tab signed in"));
    api.on("POST /auth/logout", { status: 204 }).on("GET /auth/options", async () => { await held; return ok({ password: "all", company: false }); });
    await page.goto("/documents");
    await expect.poll(() => page.evaluate(() => sessionStorage.length)).toBe(0); // the session has ended
    answer();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("signing out clears the screen before the server answers", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", empty).on("POST /auth/logout", () => new Promise(() => {}));
    await page.goto("/documents");
    await page.getByRole("button", { name: "sign out", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
    expect(api.sent("POST /auth/logout")).toHaveLength(1);
});

test("signing out on all devices with an ended session says that the others go on", async ({ page, api, signIn }) => {
    await signIn("reader");
    api.on("GET /documents", empty).on("POST /auth/logout-everywhere", problem(401, "Token expired", "unauthenticated"));
    await page.goto("/documents");
    await page.getByRole("button", { name: "Sign out on all devices" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Sign out everywhere" }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    await expect(page.getByRole("alert")).toContainText("your other devices weren't signed out");
});

test("a sign-in that fails half way leaves no session", async ({ page, api }) => {
    const tokens: (string | undefined)[] = [];
    api.on("POST /auth/token", ok({ access_token: "new-token" })).on("GET /auth/me", problem(503, "The database is unavailable"))
        .on("POST /auth/logout", (request) => { tokens.push(request.headers()["authorization"]); return { status: 204 }; });
    await page.goto("/documents");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("right");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("The database is unavailable");
    await expect.poll(() => tokens).toEqual(["Bearer new-token"]);
    expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
});

test("notes about old sign-outs are removed", async ({ page, api, signIn }) => {
    await signIn("reader");
    await page.addInitScript(() => {
        localStorage.setItem("aurora.signed-out.old", `${Date.now() - 8 * 24 * 3600 * 1000}-0.5`);
        localStorage.setItem("aurora.signed-out.recent", `${Date.now() - 3600 * 1000}-0.5`);
    });
    api.on("GET /documents", empty).on("POST /auth/logout", { status: 204 });
    await page.goto("/documents");
    await page.getByRole("button", { name: "sign out", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => Object.keys(localStorage).sort())).toEqual(["aurora.signed-out.recent", "aurora.signed-out.user-reader"]);
});

test("a page that fails says so, and the others still work", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    api.on("GET /models", ok([{ id: "broken" }])).on("GET /documents", empty);
    await page.goto("/models");
    await expect(page.getByRole("heading", { name: "Something went wrong on this page" })).toBeVisible();
    await page.getByRole("link", { name: "Documents" }).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
});
