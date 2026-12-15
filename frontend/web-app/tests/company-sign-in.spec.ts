import type { Page } from "@playwright/test";
import { expect, ok, problem, test, user, type MockApi } from "./mock-api";
import { tooWide } from "./views";

const COMPANY = "https://login.company.example";
const empty = ok({ items: [], total: 0 });

function offer(api: MockApi, password: "all" | "admins" | "none" = "all") {
    api.on("GET /auth/options", ok({ password, company: true })).on("POST /auth/oidc/start", ok({ url: `${COMPANY}/auth?client_id=aurora` }));
}

/** The company's sign-in page, which answers at once with this query. */
async function companyAnswers(page: Page, query: string) {
    await page.route(`${COMPANY}/**`, (route) => route.fulfill({ status: 302, headers: { location: `http://localhost:4173/signed-in?${query}` } }));
}

const companyButton = (page: Page) => page.getByRole("button", { name: "Sign in with company account" });

test("without a provider there is no company button", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByLabel("Password")).toBeVisible();
    await expect(companyButton(page)).toHaveCount(0);
});

test("the form is there when the API can't say how to sign in", async ({ page, api }) => {
    api.on("GET /auth/options", problem(503, "The database is unavailable"));
    await page.goto("/");
    await expect(page.getByLabel("Password")).toBeVisible();
});

test("signing in with the company account leads to the page that was asked for", async ({ page, api }) => {
    offer(api);
    await companyAnswers(page, "code=one-time&state=abc&session_state=x");
    api.on("POST /auth/oidc/finish", ok({ access_token: "new-token" })).on("GET /auth/me", ok(user("reader"))).on("GET /documents", empty);
    await page.goto("/documents?from=a-link");
    await companyButton(page).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
    expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe("/documents?from=a-link");
    expect(api.sent("POST /auth/oidc/finish").map((c) => c.body)).toEqual([{ code: "one-time", state: "abc" }]); // once
    expect(await page.evaluate(() => ({ ...sessionStorage }))).toEqual({ "aurora.token": "new-token" });
});

test("the code leaves the address before it is answered, and isn't in the history", async ({ page, api }) => {
    let answer = () => {};
    const held = new Promise<void>((resolve) => { answer = resolve; });
    offer(api);
    api.on("POST /auth/oidc/finish", async () => { await held; return problem(403, "Your company account has no access to AURORA. Ask an administrator.", "no_account"); });
    await page.goto("/documents");
    await page.goto("/signed-in?code=one-time&state=abc");
    await expect(page.getByText("Signing in…")).toBeVisible();
    await expect(page).toHaveURL("/signed-in");
    answer();
    await expect(page.getByRole("alert")).toHaveText("Your company account has no access to AURORA. Ask an administrator.");
    await page.goBack();
    await expect(companyButton(page)).toBeVisible();
    await expect(page).toHaveURL("/documents");
    expect(api.sent("POST /auth/oidc/finish")).toHaveLength(1);
});

test("a refused code says so, and the page asked for is still remembered", async ({ page, api }) => {
    offer(api);
    await companyAnswers(page, "code=old&state=abc");
    api.on("POST /auth/oidc/finish", problem(401, "Signing in with the company account didn't work. Try again.", "unauthenticated"));
    await page.goto("/documents");
    await companyButton(page).click();
    await expect(page.getByRole("alert")).toHaveText("Signing in with the company account didn't work. Try again.");
    await page.getByRole("link", { name: "Back to sign-in" }).click();
    await expect(companyButton(page)).toBeVisible();
    await expect(page).toHaveURL("/documents");
});

test("cancelling at the company says so, without the text from the address", async ({ page, api }) => {
    offer(api);
    await page.goto("/signed-in?error=access_denied&error_description=Call+0800-INVENTED&state=abc");
    await expect(page.getByRole("alert")).toHaveText("The company's sign-in was cancelled or refused.");
    await expect(page.getByText("INVENTED")).toHaveCount(0);
    expect(api.sent("POST /auth/oidc/finish")).toEqual([]);
});

test("the way back without a code shows the sign-in page", async ({ page, api }) => {
    offer(api);
    for (const address of ["/signed-in", "/signed-in?code=only"]) {
        await page.goto(address);
        await expect(companyButton(page)).toBeVisible();
        await expect(page).toHaveURL("/");
    }
});

test("a provider that can't be reached is reported, and the password still works", async ({ page, api }) => {
    offer(api);
    api.on("POST /auth/oidc/start", problem(503, "The company's sign-in can't be reached. Try again in a moment.", "provider_unavailable"));
    await page.goto("/");
    await companyButton(page).click();
    await expect(page.getByRole("alert")).toContainText("can't be reached");
    await expect(companyButton(page)).toBeEnabled();
    await expect(page.getByLabel("Password")).toBeVisible();
});

test("'back' on the company's page leaves a button that works", async ({ page, api }) => {
    offer(api);
    await page.route(`${COMPANY}/**`, (route) => route.fulfill({ contentType: "text/html", body: "<h1>Company</h1>" }));
    await page.goto("/");
    await companyButton(page).click();
    await expect(page.getByRole("heading", { name: "Company" })).toBeVisible();
    await page.goBack();
    await expect(companyButton(page)).toBeEnabled();
    // Browsers may bring the page back exactly as it was left. This one never does in tests, but
    // tells the page in the same way.
    api.on("POST /auth/oidc/start", () => new Promise(() => {}));
    await companyButton(page).click();
    await expect(companyButton(page)).toBeDisabled();
    await page.evaluate(() => window.dispatchEvent(new Event("pageshow")));
    await expect(companyButton(page)).toBeEnabled();
});

test("passwords only for administrators: the form is one click away", async ({ page, api }) => {
    offer(api, "admins");
    await page.goto("/");
    await expect(companyButton(page)).toBeVisible();
    await expect(page.getByLabel("Password")).toHaveCount(0);
    await page.getByRole("button", { name: "Use an administrator's password" }).click();
    await expect(page.getByLabel("Email")).toBeFocused();
    await expect(page.getByLabel("Password")).toBeVisible();
});

test("no passwords: only the company button", async ({ page, api }) => {
    offer(api, "none");
    await page.goto("/");
    await expect(companyButton(page)).toBeVisible();
    await expect(page.getByRole("button")).toHaveCount(1);
    await expect(page.getByLabel("Password")).toHaveCount(0);
});

test("the sign-in page with both ways fits a phone", async ({ page, api }) => {
    offer(api);
    await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    await expect(companyButton(page)).toBeVisible();
    expect(await tooWide(page)).toBe(0);
});

// --- user administration

async function openUsers(page: Page) {
    await page.goto("/admin");
    await page.getByRole("tab", { name: "Users & API keys" }).click();
}

test("an administrator connects a user by id and disconnects them", async ({ page, api, signIn }) => {
    await signIn("admin");
    offer(api);
    let connected = false;
    api.on("GET /admin/audit-events", ok([]))
        .on("GET /admin/users", () => ok([{ ...user("reader"), company_account: connected }, { ...user("integration"), company_account: false }]))
        .on("POST /admin/users/user-reader/company-account", problem(409, "Another user is connected with this company account", "conflict"));
    await openUsers(page);
    const row = page.getByRole("row").filter({ hasText: "reader@aurora.example" });
    await expect(page.getByRole("button", { name: "Company account" })).toHaveCount(1); // not for the integration client
    await row.getByRole("button", { name: "Company account" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: "Disconnect" })).toHaveCount(0);
    await dialog.getByLabel(/^Permanent id/).fill(" object-7 ");
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog.getByRole("alert")).toHaveText("Another user is connected with this company account");

    api.on("POST /admin/users/user-reader/company-account", () => { connected = !connected; return ok(); });
    await dialog.getByRole("button", { name: "Connect" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(row.locator(".MuiChip-root", { hasText: "Company account" })).toBeVisible();
    await row.getByRole("button", { name: "Company account" }).click();
    await dialog.getByRole("button", { name: "Disconnect" }).click();
    await expect(row.locator(".MuiChip-root", { hasText: "Company account" })).toHaveCount(0);
    expect(api.sent("POST /admin/users/user-reader/company-account").map((c) => c.body)).toEqual([{ subject: "object-7" }, { subject: "object-7" }, { subject: null }]);
});

test("with a provider, a new user needs no password", async ({ page, api, signIn }) => {
    await signIn("admin");
    offer(api);
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", ok([])).on("POST /admin/users", ok(user("reviewer")));
    await openUsers(page);
    await page.getByLabel("Email").fill("new@aurora.example");
    await page.getByLabel("Name").fill("New Person");
    await page.getByRole("button", { name: "Create user" }).click();
    await expect(page.getByLabel("Email")).toHaveValue("");
    expect(api.sent("POST /admin/users")[0].body).toMatchObject({ email: "new@aurora.example", password: null });
});

test("after the provider was turned off, a connected user can still be disconnected", async ({ page, api, signIn }) => {
    await signIn("admin");
    api.on("GET /admin/audit-events", ok([])).on("GET /admin/users", ok([{ ...user("reader"), company_account: true }, { ...user("reviewer"), company_account: false }]));
    await openUsers(page);
    await expect(page.getByLabel("Initial password (≥ 12)")).toHaveAttribute("required");
    await page.getByRole("button", { name: "Company account" }).click(); // one: the connected user's
    await expect(page.getByRole("dialog").getByLabel(/^Permanent id/)).toHaveCount(0);
    await expect(page.getByRole("dialog").getByRole("button", { name: "Disconnect" })).toBeVisible();
});

test("an address that looks like another site's is not gone back to", async ({ page, api }) => {
    offer(api);
    await companyAnswers(page, "code=old&state=abc");
    api.on("POST /auth/oidc/finish", problem(401, "Try again.", "unauthenticated"));
    await page.goto("http://localhost:4173//example.org/login");
    await companyButton(page).click();
    await expect(page.getByRole("link", { name: "Back to sign-in" })).toHaveAttribute("href", "/");

    api.on("POST /auth/oidc/finish", ok({ access_token: "new-token" })).on("GET /auth/me", ok(user("reader"))).on("GET /overview", problem(422, "Not now"));
    await page.evaluate(() => sessionStorage.setItem("aurora.return-to", "//example.org/login"));
    await page.goto("/signed-in?code=new&state=abc");
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
});

test("an error from the company's page leaves the address too", async ({ page, api }) => {
    offer(api);
    await page.goto("/signed-in?error=access_denied&error_description=INVENTED&state=abc");
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page).toHaveURL("/signed-in");
});

test("the page asked for is forgotten with another way of signing in", async ({ page, api }) => {
    offer(api);
    await page.addInitScript(() => { if (!sessionStorage.getItem("aurora.token")) sessionStorage.setItem("aurora.return-to", "/models"); });
    api.on("POST /auth/token", ok({ access_token: "new-token" })).on("GET /auth/me", ok(user("reader"))).on("GET /documents", empty);
    await page.goto("/documents");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("right");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
    expect(await page.evaluate(() => ({ ...sessionStorage }))).toEqual({ "aurora.token": "new-token" });
});
