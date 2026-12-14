import { expect, problem, test } from "./mock-api";
import type { Role } from "../src/api/types";
import { hiddenPart, openView, showEverything, tooWide, VIEWS } from "./views";

test.use({ viewport: { width: 390, height: 800 }, hasTouch: true });

for (const view of VIEWS) {
    test(`the view "${view.name}" fits a phone and an upright tablet`, async ({ page, api, signIn }) => {
        await signIn("admin");
        showEverything(api);
        await openView(page, view);
        for (const width of [390, 360, 768]) {
            await page.setViewportSize({ width, height: 800 });
            expect(await tooWide(page), `at ${width} px`).toBe(0);
        }
    });
}

const LISTS: { name: string; path: string; search?: string; row: (string | RegExp)[]; hidden: string }[] = [
    {
        name: "documents", path: "/documents", hidden: "Uploaded",
        row: ["invoice_nordic_example_supplies_2026-11.pdf", "in review", "contract (predicted)", "finance", "2 pages", "2 KB", "01/12/2026, 08:00:00"],
    },
    { name: "search results", path: "/documents", search: "amount", hidden: "Match", row: ["invoice_nordic_example_supplies_2026-11.pdf", "page 1", "Total amount due"] },
    {
        name: "review queue", path: "/review", hidden: "Uploaded",
        row: ["invoice_nordic_example_supplies_2026-11.pdf", "invoice 91.0%", "finance", "01/12/2026, 08:00:00", "low confidence", "iban", "total_amount"],
    },
];
for (const list of LISTS) {
    test(`the list "${list.name}" shows everything on a phone without scrolling sideways`, async ({ page, api, signIn }) => {
        await signIn("admin");
        showEverything(api);
        await page.goto(list.path);
        if (list.search) {
            await page.getByLabel(/^Full-text search/).fill(list.search);
            await page.getByRole("button", { name: "Search" }).tap();
        }
        const row = page.getByRole("row").filter({ hasText: list.row[0] });
        for (const text of list.row) await expect(row).toContainText(text);
        for (const width of [390, 360, 768]) {
            await page.setViewportSize({ width, height: 800 });
            await expect(page.getByRole("columnheader", { name: list.hidden })).toHaveCount(0);
            expect(await hiddenPart(page), `at ${width} px`).toBe(0);
            expect(await tooWide(page), `at ${width} px`).toBe(0);
        }
        // Its words are hidden to save space, but a screen reader still names the control.
        await expect(page.getByRole("combobox", { name: /Rows per page/ })).toBeVisible();
        // In a wide window each value has its own column again.
        await page.setViewportSize({ width: 1280, height: 800 });
        await expect(page.getByRole("columnheader", { name: list.hidden })).toBeVisible();
    });
}

test("signing in works on a phone, and a failure message fits", async ({ page, api }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    api.on("POST /auth/token", problem(401, "Invalid email or password"));
    await page.goto("/");
    await page.getByLabel("Email").fill("reader@aurora.example");
    await page.getByLabel("Password").fill("wrong");
    await page.getByRole("button", { name: "Sign in" }).tap();
    await expect(page.getByRole("alert")).toBeVisible();
    expect(await tooWide(page)).toBe(0);
});

const MENUS: [Role, string[]][] = [
    ["reader", ["Overview", "Documents"]],
    ["admin", ["Overview", "Documents", "Review queue", "Models", "Administration"]],
];
for (const [role, items] of MENUS) {
    test(`the menu of a ${role} opens over the page and closes after a choice`, async ({ page, api, signIn }) => {
        await signIn(role);
        showEverything(api);
        await page.goto("/");
        const menu = page.getByRole("navigation", { name: "Main menu" });
        await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
        await expect(menu).toHaveCount(0);

        await page.getByRole("button", { name: "open menu" }).tap();
        await expect(menu.getByRole("link")).toHaveText(items);
        await expect(page.getByText(`Test ${role}`)).toBeVisible();
        await expect(page.getByText("Groups: finance")).toBeVisible();
        await menu.getByRole("link", { name: "Documents" }).tap();
        await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
        await expect(menu).toHaveCount(0);
    });
}

test("the menu closes without a choice, and stands beside the page in a wide window", async ({ page, api, signIn }) => {
    await signIn("reader");
    showEverything(api);
    await page.goto("/");
    const menu = page.getByRole("navigation", { name: "Main menu" });
    const button = page.getByRole("button", { name: "open menu" });
    await button.tap();
    await expect(menu).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(button).toBeFocused();

    await button.tap();
    await expect(menu).toBeVisible();
    await page.touchscreen.tap(350, 600); // beside the menu
    await expect(menu).toHaveCount(0);

    // Turning a tablet: the open menu becomes the fixed one, and is closed after turning back.
    await button.tap();
    await page.setViewportSize({ width: 1024, height: 768 });
    await expect(menu).toBeVisible();
    await expect(button).toHaveCount(0);
    await page.setViewportSize({ width: 768, height: 1024 });
    await expect(button).toBeVisible();
    await expect(menu).toHaveCount(0);
});
