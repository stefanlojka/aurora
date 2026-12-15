// Thin fetch wrapper. The access token is kept in sessionStorage: it is cleared
// when the tab closes and is never sent to any origin but our own API.
// (Trade-off documented in docs/04-security-governance.md.)

const TOKEN_KEY = "aurora.token";

export class ApiError extends Error {
    status: number;
    code: string;
    details: Record<string, unknown>;
    requestId?: string;

    constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}, requestId?: string) {
        super(message);
        this.status = status;
        this.code = code;
        this.details = details;
        this.requestId = requestId;
    }
}

export const tokenStore = {
    get: () => sessionStorage.getItem(TOKEN_KEY),
    set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
    clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

/** True when the API can't find something, or the address holds no valid id. */
export function isNotFound(err: unknown): boolean {
    return err instanceof ApiError && (err.status === 404 || err.code === "request_validation_failed");
}

/** Where a 401 says nothing about the session of this tab. */
const NO_SESSION = ["/auth/token", "/auth/oidc/finish"];

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
    onUnauthorized = fn;
}

async function request<T>(path: string, init: RequestInit = {}, token = tokenStore.get()): Promise<Response> {
    const headers = new Headers(init.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
    const res = await fetch(`/api/v1${path}`, { ...init, headers });
    if (!res.ok) {
        let body: { error?: string; message?: string; details?: Record<string, unknown>; request_id?: string } = {};
        try {
            body = (await res.json()) ?? {};
        } catch {
            /* non-JSON error */
        }
        // A late answer to an earlier session's request ends nothing.
        if (res.status === 401 && !NO_SESSION.includes(path) && token === tokenStore.get()) onUnauthorized();
        // HTTP/2 has no status text, and a proxy's own error page no message.
        throw new ApiError(res.status, body.error ?? "error", body.message || `Request failed (HTTP ${res.status})`, body.details, body.request_id);
    }
    return res as Response & { json(): Promise<T> };
}

export const api = {
    /** `token`: instead of the one of this tab's session. */
    get: async <T>(path: string, token?: string) => (await request<T>(path, {}, token)).json() as Promise<T>,
    post: async <T>(path: string, body?: unknown) => {
        const res = await request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
        return (res.status === 204 ? undefined : await res.json()) as T; // 204: done, without an answer
    },
    patch: async <T>(path: string, body: unknown) =>
        (await request<T>(path, { method: "PATCH", body: JSON.stringify(body) })).json() as Promise<T>,
    upload: async <T>(path: string, form: FormData) => (await request<T>(path, { method: "POST", body: form })).json() as Promise<T>,
    /** Ends a session on the server, also while the page is being closed. Nobody waits for the answer. */
    revoke: (token: string) => { request("/auth/logout", { method: "POST", keepalive: true }, token).catch(() => {}); },
    blob: async (path: string) => (await request<Blob>(path)).blob(),
};

/** The parts of an error's details that help the user: which fields, gates or values it is about. */
function errorDetails(details: Record<string, unknown>): string {
    const parts: string[] = [];
    for (const key of ["fields", "failed", "groups"]) {
        if (Array.isArray(details[key])) parts.push(...details[key].map(String));
    }
    if (Array.isArray(details.allowed)) parts.push(`allowed are ${details.allowed.join(", ")}`);
    if (Array.isArray(details.errors)) {
        for (const e of details.errors as { field?: string; message?: string; loc?: unknown[]; msg?: string }[]) {
            const field = e.field ?? e.loc?.at(-1);
            parts.push([field, e.message ?? e.msg].filter(Boolean).join(": "));
        }
    }
    return parts.join("; ");
}

export function errorMessage(err: unknown): string {
    if (err instanceof ApiError) {
        if (err.status === 403 && err.details.permission) return "Your role doesn't allow this.";
        const extra = errorDetails(err.details);
        return extra ? `${err.message} (${extra})` : err.message;
    }
    return err instanceof Error ? err.message : String(err);
}
