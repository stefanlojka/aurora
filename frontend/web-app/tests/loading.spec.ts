import type { Page } from "@playwright/test";
import { expect, ok, test } from "./mock-api";
import { model } from "./data";
import { showEverything } from "./views";

// Each page's code is a file of its own, loaded when the page is first opened.

/** The names of the script files loaded so far, without their hashes. */
function scripts(page: Page): string[] {
    const names: string[] = [];
    page.on("request", (r) => { if (r.url().includes("/assets/")) names.push(new URL(r.url()).pathname.replace(/^.*\/(.+)-.{8}\.js$/, "$1")); });
    return names;
}

test("the sign-in page loads only the common code", async ({ page }) => {
    const loaded = scripts(page);
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    expect(loaded).toEqual(["index"]);
});

test("a page's code is loaded when it is opened, and the report's only with a report", async ({ page, api, signIn }) => {
    await signIn("admin");
    showEverything(api);
    const detail = { ...model("1.1.6"), report_markdown: "| gate | value |\n|---|---|\n| accuracy | 0.98 |" };
    api.on("GET /models", ok([detail])).on(`GET /models/${detail.id}`, ok(detail));
    const loaded = scripts(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    expect(loaded).toContain("OverviewPage");
    expect(loaded).not.toContain("ModelsPage");

    await page.getByRole("link", { name: "Models" }).click();
    const open = page.getByRole("button", { name: /report/i }).first();
    await expect(open).toBeVisible();
    expect(loaded).toContain("ModelsPage");
    expect(loaded).not.toContain("Report");
    await open.click();
    await expect(page.getByRole("dialog").getByRole("cell", { name: "0.98" })).toBeVisible();
    expect(loaded).toContain("Report");
});

test("after an update, an open tab offers to load again when a page's old code is gone", async ({ page, api, signIn }) => {
    await signIn("admin");
    showEverything(api);
    await page.route("**/assets/ModelsPage-*", (route) => route.fulfill({ status: 404 }));
    await page.goto("/");
    await page.getByRole("link", { name: "Models" }).click();
    await expect(page.getByRole("heading", { name: "This page couldn't be loaded" })).toBeVisible();

    // The rest of the app still works.
    await page.getByRole("link", { name: "Documents" }).click();
    await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();

    await page.getByRole("link", { name: "Models" }).click();
    await page.unroute("**/assets/ModelsPage-*");
    await page.getByRole("button", { name: "Load again" }).click();
    await expect(page.getByText("1.1.5")).toBeVisible();
});

test("a report is shown as plain text when its formatting can't be loaded", async ({ page, api, signIn }) => {
    await signIn("admin");
    const detail = { ...model("1.1.6"), report_markdown: "# Evaluation\n\nAccuracy 0.98" };
    api.on("GET /models", ok([detail])).on(`GET /models/${detail.id}`, ok(detail));
    await page.route("**/assets/Report-*", (route) => route.abort());
    await page.goto("/models");
    await page.getByRole("button", { name: /report/i }).first().click();
    await expect(page.getByRole("dialog")).toContainText("# Evaluation");
});
