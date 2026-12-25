import { test as base, expect, type Request, type Route } from "@playwright/test";
import type { Me, Role, Suggestions, UserOut } from "../src/api/types";
import permissions from "./permissions.json" with { type: "json" };

export { expect };

type Reply = { status?: number; body?: unknown; picture?: boolean };
type Handler = (request: Request) => Reply | Promise<Reply>;
export interface Call { method: string; path: string; query: URLSearchParams; body: unknown }

const PICTURE = '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="140"/>';

export const ok = (body: unknown = {}): Reply => ({ body });
export const image: Reply = { picture: true };
/** Without a connected language model, as in most installations. */
export const NO_SUGGESTIONS: Suggestions = {
    available: false, model: null, service: null, external: false, status: "none", error: null, asked: [], document_type: null, type_open: false, items: [],
};
/** An error as the API sends it. */
export const problem = (status: number, message: string, error = "error", details: Record<string, unknown> = {}): Reply =>
    ({ status, body: { error, message, details, request_id: "test" } });

/** Answers the app's API calls. A call the test didn't expect fails it. */
export class MockApi {
    readonly calls: Call[] = [];
    readonly unexpected: string[] = [];
    private readonly handlers = new Map<string, Handler>();

    /** `on("GET /documents", ...)`: the path without /api/v1 and the query. The last one wins. */
    on(call: string, reply: Reply | Handler): this {
        this.handlers.set(call, typeof reply === "function" ? reply : () => reply);
        return this;
    }

    sent(call: string): Call[] {
        return this.calls.filter((c) => `${c.method} ${c.path}` === call);
    }

    async handle(route: Route) {
        const request = route.request();
        const url = new URL(request.url());
        const path = url.pathname.replace("/api/v1", "");
        const json = request.headers()["content-type"] === "application/json";
        this.calls.push({ method: request.method(), path, query: url.searchParams, body: json ? request.postDataJSON() : null });
        const handler = this.handlers.get(`${request.method()} ${path}`);
        if (!handler) this.unexpected.push(`${request.method()} ${path}`);
        const reply = handler ? await handler(request) : problem(500, "not simulated");
        // The page may be gone by the time a slow answer is ready.
        await route.fulfill(reply.picture
            ? { contentType: "image/svg+xml", body: PICTURE }
            : reply.status === 204 ? { status: 204 }
            : { status: reply.status ?? 200, json: reply.body ?? {} }).catch(() => {});
    }
}

export function user(role: Role): Me & UserOut {
    return {
        id: `user-${role}`, email: `${role}@aurora.example`, display_name: `Test ${role}`, role, access_groups: ["finance"],
        is_active: true, permissions: permissions[role], created_at: "2026-12-01T08:00:00Z", company_account: false,
    };
}

export const test = base.extend<{ api: MockApi; signIn: (role: Role) => Promise<void> }>({
    api: [async ({ page }, use) => {
        const api = new MockApi().on("GET /auth/options", ok({ password: "all", company: false }))
            .on("GET /documents/doc-1/review/suggestions", ok(NO_SUGGESTIONS))
            .on("GET /documents/doc-2/review/suggestions", ok(NO_SUGGESTIONS));
        const errors: string[] = [];
        page.on("pageerror", (error) => errors.push(error.message));
        await page.route("**/api/**", (route) => api.handle(route));
        await use(api);
        expect(api.unexpected, "calls the test didn't expect").toEqual([]);
        expect(errors, "uncaught errors in the page").toEqual([]);
    }, { auto: true }],
    /** Opens the app as a user whose session is still valid. Call it before `page.goto`. */
    signIn: async ({ page, api }, use) => {
        await use(async (role) => {
            api.on("GET /auth/me", ok(user(role)));
            await page.addInitScript(() => sessionStorage.setItem("aurora.token", "test-token"));
        });
    },
});
