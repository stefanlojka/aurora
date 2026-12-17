import { expect, ok, problem, test, type MockApi } from "./mock-api";
import type { Page } from "@playwright/test";
import type { Field, Role } from "../src/api/types";
import { cutout } from "../src/components/PageViewer";
import { document, field, model, page as documentPage, prediction, reason, results, run } from "./data";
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

// `wide`: the window width from which every value has its own column again.
const LISTS: { name: string; path: string; search?: string; row: (string | RegExp)[]; hidden: string; wide?: number }[] = [
    {
        name: "documents", path: "/documents", hidden: "Uploaded",
        row: ["invoice_nordic_example_supplies_2026-11.pdf", "in review", "Contract (predicted)", "finance", "2 pages", "2 KB", "01/12/2026, 08:00:00"],
    },
    { name: "search results", path: "/documents", search: "amount", hidden: "Match", row: ["invoice_nordic_example_supplies_2026-11.pdf", "page 1", "Total amount due"] },
    {
        name: "review queue", path: "/review", hidden: "Uploaded", wide: 1536,
        row: ["invoice_nordic_example_supplies_2026-11.pdf", "invoice 91.0%", "finance", "01/12/2026, 08:00:00", "low confidence", "iban", "total_amount"],
    },
];
for (const list of LISTS) {
    test(`the list "${list.name}" shows everything on a phone without scrolling sideways`, async ({ page, api, signIn }) => {
        await signIn("admin");
        showEverything(api);
        await page.goto(list.path);
        if (list.search) {
            await page.getByLabel(/^Search in text/).fill(list.search);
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
        await page.setViewportSize({ width: list.wide ?? 1280, height: 800 });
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
    // An open menu hides the header from the search by role, so this waits for the turned window.
    await expect(page.getByRole("button", { name: "sign out", exact: true })).toBeVisible();
    await expect(menu).toBeVisible();
    await expect(button).toHaveCount(0);
    await page.setViewportSize({ width: 768, height: 1024 });
    await expect(button).toBeVisible();
    await expect(menu).toHaveCount(0);
});

const low = [reason("low_confidence", "Below the threshold")];
const word = (x0: number, y0: number, width = 0.1) => ({ x0, y0, x1: x0 + width, y1: y0 + 0.02 });
const A4 = { width: 1654, height: 2339 };

async function openReview(page: Page, api: MockApi, fields: () => Field[]) {
    showEverything(api);
    api.on("GET /documents/doc-1/results", () => ok(results({ fields: fields() })))
        .on("GET /documents/doc-1/pages", ok([documentPage(1, A4), documentPage(2, A4), documentPage(3, { has_image: false, text: "Only text" })]));
    await page.goto("/review/doc-1");
    await expect(page.getByRole("heading", { name: /^Review: / })).toBeVisible();
}

test("an uncertain value, its place on the page and its buttons fit on the screen of a phone or tablet together", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    await openReview(page, api, () => [
        field("iban", { page_number: 2, value: "SE4550000000058398257466", review_reasons: low, bboxes: [word(0.7, 0.8)] }),
        field("address", { page_number: 2, review_reasons: low, bboxes: [word(0.1, 0.5), word(0.1, 0.53)] }), // on two lines
    ]);
    const card = page.getByTestId("field-iban");
    const place = card.getByRole("button", { name: "show iban on page 2" });
    const actions = ["confirm", "correct", "reject"].map((a) => card.getByRole("button", { name: `${a} iban` }));
    await card.evaluate((e) => e.scrollIntoView());
    await expect(place.locator("img")).toBeVisible();
    // The last two are tablets held sideways. The page only stands beside the fields from 1200 px up.
    for (const size of [{ width: 360, height: 640 }, { width: 390, height: 800 }, { width: 1024, height: 768 }, { width: 1199, height: 800 }]) {
        await page.setViewportSize(size);
        await card.evaluate((e) => e.scrollIntoView());
        for (const part of [place, card.getByText("SE4550000000058398257466"), card.getByText("Below the threshold"), ...actions]) {
            await expect(part).toBeInViewport({ ratio: 1 });
        }
        expect((await place.boundingBox())!.width).toBeLessThanOrEqual(480); // the buttons stay close
    }
    await page.setViewportSize({ width: 390, height: 800 });
    for (const button of actions) expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);

    // The mark lies on the value's place in the image, inside the cut-out, at twice the size of the whole page.
    const frame = (await place.boundingBox())!, mark = (await place.getByTitle("iban").boundingBox())!, picture = (await place.locator("img").boundingBox())!;
    expect((mark.x - picture.x) / picture.width).toBeCloseTo(0.7, 2);
    expect((mark.y - picture.y) / picture.height).toBeCloseTo(0.8, 2);
    expect(picture.width / frame.width).toBeCloseTo(2, 1);
    expect(picture.height / picture.width).toBeCloseTo(A4.height / A4.width, 2);
    expect(mark.x > frame.x && mark.x + mark.width < frame.x + frame.width).toBe(true);
    expect(mark.y > frame.y && mark.y + mark.height < frame.y + frame.height).toBe(true);

    await expect(page.getByRole("button", { name: "show address on page 2" }).getByTitle("address")).toHaveCount(2);
    // Two cut-outs of page 2 and the whole page 1: each image is loaded once.
    expect(api.calls.map((c) => c.path).filter((path) => path.endsWith("/image")).sort()).toEqual(["/documents/doc-1/pages/1/image", "/documents/doc-1/pages/2/image"]);

    await page.setViewportSize({ width: 1200, height: 800 });
    await expect(place).toHaveCount(0);
});

test("a cut-out stays on the page and shows the start of a long value", () => {
    const part = (...boxes: ReturnType<typeof word>[]) => cutout(boxes);
    expect(part(word(0, 0))).toEqual({ x: 0, y: 0, width: 0.5, height: expect.closeTo(0.1) });
    const corner = part(word(0.9, 0.98));
    expect([corner.x + corner.width, corner.y + corner.height]).toEqual([expect.closeTo(1), expect.closeTo(1)]);
    expect(part(word(0.1, 0.5, 0.7)).width).toBeCloseTo(0.76); // wider than half the page
    expect(part(word(0, 0.5, 1))).toMatchObject({ x: 0, width: 1 });
    const long = part(word(0.1, 0.2), word(0.1, 0.9));
    expect([long.y, long.height]).toEqual([expect.closeTo(0.16), 0.3]);
});

test("a tap on the cut-out opens the whole page, and a button leads back", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    await openReview(page, api, () => [
        ...["a", "b", "c"].map((name) => field(name)), field("iban", { page_number: 2, review_reasons: low, bboxes: [word(0.7, 0.8)] }),
        ...["d", "e", "f"].map((name) => field(name)),
    ]);
    await page.getByRole("button", { name: "show iban on page 2" }).tap();
    const whole = page.getByAltText("Page 2");
    await expect(whole).toBeInViewport({ ratio: 0.9 });
    await expect(whole.locator("..").getByTitle("iban")).toBeInViewport();
    await page.getByRole("button", { name: "Back to iban" }).tap();
    await expect(page.getByRole("button", { name: "confirm iban" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Back to iban" })).toHaveCount(0);

    // Another page at the top must not release the image that the cut-out still shows.
    await page.getByRole("tab", { name: "Page 1" }).tap();
    await expect(page.getByAltText("Page 1")).toBeVisible();
    const usable = await page.locator("img[src^=blob]").evaluateAll((images) =>
        Promise.all(images.map((i) => fetch((i as HTMLImageElement).src).then(() => true, () => false))));
    expect(usable).toEqual([true, true]);
});

test("on a tablet held sideways, the whole page opens at the value, with the way back in view", async ({ page, api, signIn }) => {
    await page.setViewportSize({ width: 1024, height: 768 });
    await signIn("reviewer");
    await openReview(page, api, () => [
        field("iban", { page_number: 2, review_reasons: low, bboxes: [word(0.7, 0.8)] }), field("total", { page_number: 2, review_reasons: low, bboxes: [word(0.7, 0.1)] }),
    ]);
    for (const name of ["iban", "total", "iban"]) {
        await page.getByRole("button", { name: `show ${name} on page 2` }).tap();
        const mark = page.getByAltText("Page 2").locator("..").getByTitle(name), back = page.getByRole("button", { name: `Back to ${name}` });
        await expect(mark).toBeInViewport({ ratio: 1 });
        await expect(back).toBeInViewport({ ratio: 1 });
        const place = (await mark.boundingBox())!;
        expect(place.y).toBeGreaterThan(64); // below the header
        expect(place.y + place.height).toBeLessThan((await back.boundingBox())!.y);
        await back.tap();
        await expect(page.getByRole("button", { name: `confirm ${name}` })).toBeInViewport({ ratio: 1 });
    }
});

test("a certain value shows its place on request, and a field without one says so", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    await openReview(page, api, () => [
        field("vendor", { bboxes: [word(0.1, 0.1)] }),
        field("due_date", { value: null, page_number: null, review_reasons: low }),
        field("note", { page_number: 3, bboxes: [word(0.1, 0.1)] }), // this page has no image
    ]);
    const place = page.getByRole("button", { name: "show vendor on page 1" });
    await expect(place).toHaveCount(0);
    await page.getByRole("button", { name: "show place of vendor" }).tap();
    await expect(place.locator("img")).toBeVisible();

    await expect(page.getByTestId("field-due_date")).toContainText("No place on the page is marked for this field.");
    await page.getByRole("button", { name: "show page for note" }).tap();
    await expect(page.getByText("Only text")).toBeInViewport();
});

test("a page image that can't be loaded is reported in the field", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    showEverything(api);
    api.on("GET /documents/doc-1/pages/2/image", problem(503, "Storage unavailable"));
    api.on("GET /documents/doc-1/results", ok(results({ fields: [field("iban", { page_number: 2, review_reasons: low, bboxes: [word(0.7, 0.8)] })] })))
        .on("GET /documents/doc-1/pages", ok([documentPage(1, A4), documentPage(2, A4)]));
    await page.goto("/review/doc-1");
    await expect(page.getByTestId("field-iban")).toContainText("No page image available.");
});

test("a whole review works by touch", async ({ page, api, signIn }) => {
    await signIn("reviewer");
    let fields = [
        field("iban", { value: "SE00", review_reasons: low, bboxes: [word(0.1, 0.5)] }), field("total", { value: "100.00", review_reasons: low, bboxes: [word(0.1, 0.6)] }),
        field("due_date", { value: "2026-12-30", review_reasons: low, bboxes: [word(0.1, 0.7)] }),
    ];
    const decide = (name: string, change: Partial<Field>) => () => { fields = fields.map((f) => (f.name === name ? { ...f, ...change } : f)); return ok(); };
    await openReview(page, api, () => fields);
    api.on("POST /documents/doc-1/review/fields/field-iban", decide("iban", { status: "corrected", final_value: "SE11" }))
        .on("POST /documents/doc-1/review/fields/field-total", decide("total", { status: "confirmed", final_value: "100.00" }))
        .on("POST /documents/doc-1/review/fields/field-due_date", decide("due_date", { status: "rejected" }))
        .on("POST /documents/doc-1/review/approve", ok())
        .on("GET /documents/doc-1", ok({ document: document({ status: "APPROVED" }), run: run(), stages: [], prediction }));

    await page.getByRole("button", { name: "correct iban" }).tap();
    await expect(page.getByRole("button", { name: "show iban on page 1" })).toBeInViewport({ ratio: 1 }); // while typing
    await page.getByLabel("iban value").fill("SE11");
    await page.getByRole("button", { name: "Save" }).tap();
    await expect(page.getByTestId("field-iban")).toContainText("predicted: SE00");

    // A decision must not move the next field's buttons under the finger.
    const next = page.getByRole("button", { name: "confirm due_date" });
    await page.getByTestId("field-total").evaluate((e) => e.scrollIntoView());
    const before = (await next.boundingBox())!.y;
    await page.getByRole("button", { name: "confirm total" }).tap();
    await expect(page.getByTestId("field-total")).toContainText("confirmed");
    expect((await next.boundingBox())!.y).toBeCloseTo(before, 0);

    await page.getByRole("button", { name: "reject due_date" }).tap();
    await page.getByRole("button", { name: "Approve" }).tap();
    await expect(page).toHaveURL(/\/documents\/doc-1$/);
    expect(api.calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
        { action: "correct", value: "SE11" }, { action: "confirm" }, { action: "reject" }, { comment: null },
    ]);
});

test("the models fit a tablet held either way and a laptop, with every metric", async ({ page, api, signIn }) => {
    await signIn("admin");
    const metrics = {
        test_macro_f1: 0.987, test_min_class_recall: 0.951, test_holdout_template_accuracy: 0.912,
        test_ece: 0.067, test_review_rate: 0.358, test_extraction_micro_f1: 0.883,
    };
    api.on("GET /models", ok([
        model("1.1.7", { stage: "production", metrics, promoted_at: "2026-12-12T08:00:00Z", promoted_by: "admin@aurora.example" }),
        model("1.4.0", {
            metrics, dataset_version: "synthetic-v2+cuad+fatura+us-medical-forms+us-application-forms",
            quality_gates: { passed: false, failed: ["test_holdout_template_accuracy", "test_ece"], results: [], recorded_passed: false },
        }),
    ]));
    await page.goto("/models");
    const row = page.getByTestId("models-table").getByRole("row").filter({ hasText: "1.1.7" });
    for (const size of [{ width: 768, height: 1024 }, { width: 1024, height: 768 }, { width: 1280, height: 800 }, { width: 1536, height: 900 }, { width: 1679, height: 900 }, { width: 1680, height: 900 }]) {
        await page.setViewportSize(size);
        // Each metric has its own column at every width; below 1680 px the other details stand under the version.
        await expect(page.getByRole("columnheader", { name: "Macro F1" })).toBeVisible();
        await expect(page.getByRole("columnheader", { name: size.width >= 1680 ? "Thresholds" : "Version" })).toBeVisible();
        for (const text of ["production", "0.987", "0.951", "0.912", "0.067", "0.358", "0.883", "type ≥ 0.6", "admin@aurora.example"]) {
            await expect(row, `at ${size.width} px`).toContainText(text);
        }
        expect(await hiddenPart(page), `at ${size.width} px`).toBe(0);
        expect(await tooWide(page), `at ${size.width} px`).toBe(0);
    }
});
