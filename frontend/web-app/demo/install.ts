// Answers the app's API calls in the page. Nothing a visitor types is sent anywhere.
import recording from "./recording/recording.json";
import { ibanIsValid } from "./rules";
import { DemoServer, type Recording } from "./server";
import type { Results } from "../src/api/types";

const files = (found: Record<string, unknown>) => new Map(Object.entries(found).map(([path, url]) => [path.split("/").at(-1)!, url as string]));
const originals = files(import.meta.glob("../../../samples/*.{pdf,png}", { query: "?url", import: "default", eager: true }));
const pictures = files(import.meta.glob("./recording/pages/*.png", { query: "?url", import: "default", eager: true }));

const recorded = recording as unknown as Recording;
export const recordedOn = recorded.recorded_on;
export const languageModel = recorded.language_model;
const server = new DemoServer(recorded);
const browserFetch = window.fetch.bind(window);

const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
let results = server.integrationResults();
export const approvedResults = { subscribe, get: () => results };

/** How far the visitor is with the invoice of the tour (Guide.tsx). */
const guidedId = recorded.documents.find((d) => d.detail.document.filename === "invoice-invalid-iban.pdf")!.detail.document.id;
const progress = () => {
    const { document, fields } = server.answer("GET", `/documents/${guidedId}/results`).body as Results;
    const iban = fields.find((f) => f.name === "iban")!;
    const settled = iban.status === "rejected" || (iban.status !== "pending" && ibanIsValid(iban.final_value ?? ""));
    return { id: guidedId, status: document.status, touched: iban.status !== "pending", settled };
};
let guided = progress();
export const guidedInvoice = { subscribe, get: () => guided };

/** A page's picture or an original: files that were published with the demo. */
function fileOf(path: string): string | undefined {
    const [, id, page] = /^\/documents\/([^/]+)\/(?:content|pages\/(\d+)\/image)$/.exec(path) ?? [];
    const filename = recorded.documents.find((d) => d.detail.document.id === id)?.detail.document.filename;
    return filename && (page ? pictures.get(`${filename}-${page}.png`) : originals.get(filename));
}

window.fetch = async (input, init) => {
    const address = input instanceof Request ? input.url : String(input);
    if (!address.startsWith("/api/v1/")) return browserFetch(input, init);
    const path = address.slice("/api/v1".length);
    if (path.startsWith("/auth/logout")) {
        location.reload(); // signing out starts the demo over
        return new Promise(() => {});
    }
    const file = fileOf(path);
    if (file) return browserFetch(file);
    const { status, body } = server.answer(init?.method ?? "GET", path, typeof init?.body === "string" ? JSON.parse(init.body) : {});
    if (init?.method === "POST" && status === 200) {
        results = server.integrationResults();
        guided = progress();
        listeners.forEach((listener) => listener());
    }
    return Response.json(body, { status });
};
