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
    await page.getByRole("button", { name: "sign out" }).click();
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
