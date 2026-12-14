import { expect, problem, test } from "./mock-api";
import type { Role } from "../src/api/types";
import { openView, showEverything, tooWide, VIEWS } from "./views";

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
