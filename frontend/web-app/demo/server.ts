// Stands in for AURORA's API in the visitor's browser (ADR 0016). What AURORA read in the samples
// is recorded (scripts/record_demo.py). What the visitor decides is handled here as the API does it
// (backend/app/workflows/review.py), and is forgotten when the page is closed.
import type {
    Approved, AuditEvent, DocumentDetail, DocumentOut, DocumentStatus, Field, FieldSpec, History, Me, ModelVersion, Overview, Page,
    QueueItem, Results, ReviewDecision, SearchHit, Suggestion, Suggestions,
} from "../src/api/types";
import { Refused, normalizeInput, validate, type Values } from "./rules";

/** What a reviewer gets when the document has a certain type. */
export interface Reading { fields: Field[]; validation: Results["validation"]; routing: NonNullable<Results["run"]>["routing"] }
/** What the language model answered when it was asked for the recording. */
export interface RecordedAnswer { asked: string[]; document_type: string | null; items: Suggestion[] }
export interface RecordedDocument {
    detail: DocumentDetail; results: Results; pages: Page[]; history: History;
    /** For every type but the one AURORA chose. */
    readings: Record<string, Reading>;
    /** `first`: before anybody has decided about the type. `later`: after that, for the types it was asked about. */
    suggestions: { first: RecordedAnswer | null; later: Record<string, RecordedAnswer>; /** If on another day than the others. */ recorded_on?: string };
}
export interface Recording {
    recorded_on: string;
    ruleset_version: string;
    schema_version: string;
    me: Me;
    document_types: Record<string, FieldSpec[]>;
    models: ModelVersion[];
    overview: Overview;
    documents: RecordedDocument[];
    language_model: { model: string; service: string; external: boolean; recorded_on: string } | null;
}

/** What GET /api/v1/integration/v1/results answers another system. */
export interface IntegrationResults { items: Record<string, unknown>[]; next_since: string | null }

class Problem extends Error {
    readonly status: number;
    readonly code: string;
    readonly details: Record<string, unknown>;
    constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
        super(message);
        this.status = status;
        this.code = code;
        this.details = details;
    }
}
const notFound = (what: string) => new Problem(404, "not_found", `${what} not found`);
const invalidState = (message: string, details = {}) => new Problem(409, "invalid_state", message, details);
const refused = (message: string) => new Problem(422, "validation_failed", message);

const WAIT_MS = 1200; // the recorded answer comes a moment later, as a real one does
const TYPE = "document_type";
/** As worth_asking and _adds_nothing in backend/app/workflows/suggestions.py. */
const worthAsking = (f: Field) => f.status === "pending" && (!f.value || f.review_reasons.length > 0);
const addsNothing = (s: Suggestion, value: string | null) => s.doubt !== "date_order" && value === (s.other ?? s.value);

const shownValue = (f: Field) => f.status === "pending" ? f.value : f.final_value;
const tally = (values: string[]) => {
    const counts: Record<string, number> = {};
    for (const value of values) counts[value] = (counts[value] ?? 0) + 1;
    return counts;
};

export class DemoServer {
    private readonly rec: Recording;
    private readonly now: () => Date;
    private nextEvent: number;
    /** What the visitor asked the language model: document and type -> when, and the recorded answer. */
    private readonly questions = new Map<string, { at: number; asked: string[]; answer: RecordedAnswer }>();

    constructor(recording: Recording, now: () => Date = () => new Date()) {
        this.rec = structuredClone(recording);
        this.now = now;
        // For a visitor who changes the type back.
        for (const { results, readings } of this.rec.documents) {
            readings[results.prediction!.label] = structuredClone({ fields: results.fields, validation: results.validation, routing: results.run!.routing });
        }
        this.nextEvent = 1 + Math.max(0, ...this.rec.documents.flatMap((d) => d.history.events.map((e) => e.id)));
    }

    /** `path` without /api/v1, with its query. */
    answer(method: string, path: string, body: Record<string, unknown> = {}): { status: number; body: unknown } {
        try {
            return { status: 200, body: structuredClone(this.route(method, new URL(path, "http://demo"), body)) };
        } catch (err) {
            const problem = err instanceof Refused ? refused(err.message) : err;
            if (!(problem instanceof Problem)) throw err;
            return { status: problem.status, body: { error: problem.code, message: problem.message, details: problem.details, request_id: "demo" } };
        }
    }

    integrationResults(): IntegrationResults {
        const approved = this.rec.documents.filter((d) => d.results.approved)
            .sort((a, b) => a.results.approved!.created_at.localeCompare(b.results.approved!.created_at));
        return {
            items: approved.map(({ results: { document, approved: result } }) => ({
                document_id: document.id, external_filename: document.filename, access_group: document.access_group,
                document_type: result!.document_type, schema_version: result!.schema_version, fields: result!.fields,
                approved_at: result!.created_at, approval_mode: result!.approval_mode,
                provenance: Object.fromEntries(["model_name", "model_version", "dataset_version", "ruleset_version", "type_corrected", "run_id"]
                    .map((key) => [key, result!.provenance[key]])),
            })),
            next_since: approved.at(-1)?.results.approved!.created_at ?? null,
        };
    }

    private route(method: string, url: URL, body: Record<string, unknown>): unknown {
        const [first, second, third, fourth, fifth] = url.pathname.split("/").slice(1);
        const call = `${method} ${url.pathname}`;
        const limit = Number(url.searchParams.get("limit") ?? 50);
        const offset = Number(url.searchParams.get("offset") ?? 0);
        const part = <T>(items: T[]) => ({ items: items.slice(offset, offset + limit), total: items.length });

        if (call === "GET /auth/me") return this.rec.me;
        if (call === "GET /document-types") return this.rec.document_types;
        if (call === "GET /overview") return this.overview();
        if (call === "GET /models") return this.rec.models.map(({ report_markdown: _, ...model }) => model);
        if (method === "GET" && first === "models") {
            const model = this.rec.models.find((m) => m.id === second);
            if (!model) throw notFound("Model version");
            return model;
        }
        if (call === "GET /review/queue") return part(this.queue());
        if (call === "GET /documents") {
            const newest = [...this.rec.documents].sort((a, b) => b.detail.document.created_at.localeCompare(a.detail.document.created_at));
            return part(newest.map((d) => ({ ...d.results.document, predicted_type: d.results.prediction?.label ?? null })));
        }
        if (call === "POST /documents/search") {
            const hits = this.search(String(body.q ?? ""));
            const from = Number(body.offset ?? 0);
            return { items: hits.slice(from, from + Number(body.limit ?? 20)), total: hits.length };
        }
        if (first === "documents" && second) {
            const d = this.find(second);
            if (method === "GET" && !third) return d.detail;
            if (method === "GET" && !fourth && (third === "results" || third === "pages" || third === "history")) return d[third];
            if (method === "GET" && third === "review" && fourth === "suggestions") return this.suggestions(d);
            if (method === "POST" && third === "review") {
                if (d.results.document.status !== "IN_REVIEW") throw invalidState(`Document is ${d.results.document.status}, not IN_REVIEW`);
                const comment = typeof body.comment === "string" ? body.comment : null;
                if (fourth === "suggestions") return this.ask(d);
                if (fourth === "fields") return this.reviewField(d, fifth, String(body.action), body.value, comment);
                if (fourth === "classification") return this.reclassify(d, String(body.document_type), comment);
                if (fourth === "approve") return this.approve(d, comment);
                if (fourth === "reject") return this.reject(d, String(body.reason ?? ""));
            }
        }
        throw new Problem(404, "not_in_demo", "This isn't part of the demo");
    }

    private find(id: string): RecordedDocument {
        const found = this.rec.documents.find((d) => d.results.document.id === id);
        if (!found) throw notFound("Document");
        return found;
    }

    private queue(): QueueItem[] {
        return this.rec.documents.filter((d) => d.results.document.status === "IN_REVIEW").map(({ results: { document, run, prediction } }) => {
            const { document_reasons = [], field_reasons = {}, review_required = true } = run?.routing ?? {};
            return {
                document, predicted_type: prediction?.label ?? null, confidence: prediction?.confidence ?? null, review_required, document_reasons,
                reason_count: document_reasons.length + Object.values(field_reasons).flat().length, fields_flagged: Object.keys(field_reasons).sort(),
            };
        }).sort((a, b) => Number(b.review_required) - Number(a.review_required) || a.document.created_at.localeCompare(b.document.created_at));
    }

    private overview(): Overview {
        return {
            ...this.rec.overview,
            documents_by_status: tally(this.rec.documents.map((d) => d.results.document.status)),
            field_review_status: tally(this.rec.documents.flatMap((d) => d.results.fields.map((f) => f.status))),
        };
    }

    /** Simpler than AURORA's search, which also finds other forms of a word. */
    private search(query: string): SearchHit[] {
        const words = query.toLowerCase().replaceAll('"', " ").split(/\s+/).filter(Boolean);
        const typed = words.join("");
        if (!typed) return [];
        const has = (text: string | null) => (text ?? "").toLowerCase().replace(/\s/g, "").includes(typed);
        const hits: SearchHit[] = [];
        for (const { results, pages } of this.rec.documents) {
            const { document } = results;
            const in_filename = has(document.filename);
            const found = results.fields.filter((f) => has(shownValue(f)));
            const before = hits.length;
            for (const { page_number, text } of pages) {
                const lower = text.toLowerCase();
                const inText = words.every((word) => lower.includes(word));
                const fields = found.filter((f) => f.page_number === page_number).map((f) => ({ name: f.name, value: shownValue(f)! }));
                if (!inText && !fields.length) continue;
                const at = lower.indexOf(words[0]);
                const around = text.slice(Math.max(0, at - 50), at + words[0].length + 70);
                const start = Math.min(at, 50);
                const snippet = inText ? `${around.slice(0, start)}<<${around.slice(start, start + words[0].length)}>>${around.slice(start + words[0].length)}` : "";
                hits.push({ document, page_number, snippet: snippet.replace(/\s+/g, " "), rank: 0, in_filename, fields });
            }
            if (in_filename && hits.length === before) hits.push({ document, page_number: null, snippet: "", rank: 0, in_filename, fields: [] });
        }
        return hits.sort((a, b) => Number(b.in_filename || b.fields.length > 0) - Number(a.in_filename || a.fields.length > 0));
    }

    private questionKey(d: RecordedDocument) {
        return `${d.results.document.id} ${this.typeOf(d)}`;
    }

    private suggestions(d: RecordedDocument): Suggestions & { recorded_on?: string } {
        const { document, fields } = d.results;
        const { first, later } = d.suggestions;
        const undecided = document.document_type === null;
        const question = this.questions.get(this.questionKey(d));
        const recorded = question?.answer ?? (undecided ? first : later[this.typeOf(d)]);
        const model = this.rec.language_model;
        if (document.status !== "IN_REVIEW" || !model || !recorded) {
            return { available: false, model: null, service: null, external: false, status: "none", error: null, asked: [], document_type: null, type_open: false, items: [] };
        }
        const open = recorded.asked.filter((name) => name === TYPE ? undecided : fields.some((f) => f.name === name && worthAsking(f)));
        const ready = question && this.now().getTime() - question.at >= WAIT_MS;
        const type = ready ? recorded.document_type : null;
        const pending = fields.filter((f) => f.status === "pending");
        return {
            available: true, ...model, recorded_on: d.suggestions.recorded_on ?? model.recorded_on, error: null, asked: question?.asked ?? open,
            status: !question ? "none" : ready ? "ready" : "waiting",
            document_type: type,
            type_open: Boolean(type && type !== this.typeOf(d) && undecided),
            items: ready ? recorded.items.filter((s) => pending.some((f) => f.name === s.field && !addsNothing(s, f.value))) : [],
        };
    }

    /** Replays the recorded answer. Nothing is sent anywhere. */
    private ask(d: RecordedDocument): Suggestions {
        const state = this.suggestions(d);
        if (!state.available) throw invalidState("No language model is connected");
        if (state.status === "none") {
            if (!state.asked.length) throw invalidState("Nothing is missing or in doubt, so there is nothing to ask");
            const { first, later } = d.suggestions;
            const answer = (d.results.document.document_type === null ? first : later[this.typeOf(d)])!;
            this.questions.set(this.questionKey(d), { at: this.now().getTime(), asked: state.asked, answer });
            this.record(d, "suggestions.request", {
                run_id: d.results.run!.id, model: state.model, service: state.service, external: state.external,
                fields: state.asked.filter((name) => name !== TYPE).length, type: state.asked.includes(TYPE),
            });
        }
        return this.suggestions(d);
    }

    private reviewField(d: RecordedDocument, id: string, action: string, value: unknown, comment: string | null): Field {
        const field = d.results.fields.find((f) => f.id === id);
        if (!field) throw notFound("Field");
        const state = () => ({ value: shownValue(field), status: field.status });
        const before = state();
        const { model, items } = this.suggestions(d);
        const offered = items.filter((s) => s.field === field.name).flatMap((s) => s.other ? [s.value, s.other] : [s.value]);
        let suggested = {};
        if (action === "confirm") {
            if (!field.value) throw refused("A missing value cannot be confirmed; enter a correction");
            field.final_value = field.value;
            field.status = "confirmed";
        } else if (action === "correct") {
            if (typeof value !== "string") throw refused("A corrected value is required");
            field.final_value = normalizeInput(field.data_type, value);
            field.status = field.final_value !== field.value ? "corrected" : "confirmed";
            if (offered.some((o) => normalizeInput(field.data_type, o) === field.final_value)) suggested = { suggested_by: model };
        } else if (action === "reject") {
            if (field.required) throw refused("Required fields cannot be rejected; enter a correction");
            field.final_value = null;
            field.status = "rejected";
        } else {
            throw refused(`Unknown action ${action}`);
        }
        field.reviewed_by = this.rec.me.id;
        field.reviewed_at = this.now().toISOString();
        this.decide(d, `${action}_field`, field.name, before, { ...state(), ...suggested }, comment);
        return field;
    }

    private reclassify(d: RecordedDocument, type: string, comment: string | null): DocumentOut {
        const specs = this.rec.document_types[type];
        if (!specs) throw refused("Unknown document type");
        const previous = this.typeOf(d);
        const { type_open, document_type: named, model } = this.suggestions(d);
        if (previous === type) {
            if (!type_open) throw refused("Document already has this type");
            // Against the type the language model named. Now it can be asked for the values.
            this.questions.delete(this.questionKey(d));
            this.change(d, { document_type: type });
            this.decide(d, "confirm_type", "document_type", { document_type: previous }, { document_type: type }, comment);
            return d.results.document;
        }
        const takenOver = type_open && named === type ? { suggested_by: model } : {};
        const { results } = d;
        const reading = structuredClone(d.readings[type]);
        // A field the visitor has decided stays as decided, if the new type has it.
        const decided = results.fields.filter((f) => f.status !== "pending" && specs.some((s) => s.name === f.name));
        for (const f of decided) f.required = specs.find((s) => s.name === f.name)!.required;
        results.fields = [...decided, ...reading.fields.filter((f) => !decided.some((kept) => kept.name === f.name))];
        results.validation = reading.validation;
        const field_reasons = Object.fromEntries(results.fields.filter((f) => f.review_reasons.length).map((f) => [f.name, f.review_reasons]));
        for (const run of [d.detail.run!, results.run!]) run.routing = { ...reading.routing!, review_required: true, field_reasons };
        this.change(d, { document_type: type });
        this.decide(d, "reclassify", "document_type", { document_type: previous }, { document_type: type, ...takenOver }, comment);
        return results.document;
    }

    private approve(d: RecordedDocument, comment: string | null): Approved {
        const { results } = d;
        const type = this.typeOf(d);
        const specs = this.rec.document_types[type];
        const unresolved = results.fields.filter((f) => f.status === "pending" && f.review_reasons.length).map((f) => f.name);
        if (unresolved.length) throw invalidState("Flagged fields must be reviewed before approval", { fields: unresolved });
        const { type_open, items: open } = this.suggestions(d);
        if (type_open) throw invalidState("Decide about the document type the language model suggests before approval");
        if (open.length) throw invalidState("Decide about the language model's suggestions before approval", { fields: open.map((s) => s.field) });
        // What the last decision about a field, or the type, says about where the value came from.
        const suggestedBy = Object.fromEntries(d.history.decisions.map((x) => [x.target, x.after?.suggested_by]));
        const final: Values = Object.fromEntries(results.fields.map((f) => [f.name, shownValue(f)]));
        const now = this.now().toISOString();
        const outcomes = validate(type, specs, final, now.slice(0, 10));
        const errors = outcomes.filter((o) => !o.passed && o.severity === "error");
        if (errors.length) {
            throw invalidState("Correct these values before approval, or reject the fields that are optional",
                { errors: errors.map((e) => ({ rule: e.rule_id, field: e.field_name, message: e.message })) });
        }
        for (const f of results.fields) {
            if (f.status === "pending") Object.assign(f, { status: "confirmed", final_value: f.value });
        }
        const checks = outcomes.map((o) => ({ ...o, phase: "approval", ruleset_version: this.rec.ruleset_version }));
        results.validation = [...checks.sort((a, b) => a.rule_id.localeCompare(b.rule_id)), ...results.validation];
        const { prediction } = results;
        results.approved = {
            id: crypto.randomUUID(), document_id: results.document.id, schema_version: this.rec.schema_version, document_type: type,
            fields: Object.fromEntries(specs.map((s) => [s.name, final[s.name] ?? null])),
            provenance: {
                run_id: results.run!.id, model_name: prediction?.model_name, model_version: prediction?.model_version,
                dataset_version: prediction?.dataset_version, predicted_type: prediction?.label, predicted_confidence: prediction?.confidence,
                type_corrected: Boolean(prediction && prediction.label !== type),
                ...(suggestedBy[TYPE] ? { type_suggested_by: suggestedBy[TYPE] } : {}), ruleset_version: this.rec.ruleset_version,
                fields: Object.fromEntries(results.fields.map((f) => [f.name, {
                    status: f.status, page: f.value ? f.page_number : null, span: f.value && f.span_start !== null ? [f.span_start, f.span_end] : null,
                    extractor_version: f.extractor_version, confidence: f.confidence,
                    ...(suggestedBy[f.name] ? { suggested_by: suggestedBy[f.name] } : {}),
                }])),
            },
            approved_by: this.rec.me.email, approval_mode: "human", created_at: now,
        };
        this.change(d, { document_type: type });
        this.move(d, "APPROVED", { mode: "human", reason: null });
        this.decide(d, "approve", "document", null, { document_type: type, mode: "human" }, comment);
        return results.approved;
    }

    private reject(d: RecordedDocument, reason: string): DocumentOut {
        if (!reason.trim()) throw refused("A rejection reason is required");
        this.move(d, "REJECTED", { reason: reason.slice(0, 500) });
        this.decide(d, "reject", "document", null, { status: "REJECTED" }, reason.slice(0, 2000));
        return d.results.document;
    }

    private typeOf(d: RecordedDocument): string {
        return d.results.document.document_type ?? d.results.prediction!.label;
    }

    /** The document is in two answers. */
    private change(d: RecordedDocument, changes: Partial<DocumentOut>) {
        for (const document of [d.detail.document, d.results.document]) Object.assign(document, changes, { updated_at: this.now().toISOString() });
    }

    private move(d: RecordedDocument, status: DocumentStatus, details: Record<string, unknown>) {
        const from = d.results.document.status;
        this.change(d, { status });
        this.record(d, "document.status_changed", { from, to: status, ...details });
    }

    private decide(d: RecordedDocument, action: string, target: string, before: ReviewDecision["before"], after: ReviewDecision["after"], comment: string | null) {
        const run_id = d.results.run!.id;
        const decision: ReviewDecision = {
            id: crypto.randomUUID(), run_id, reviewer_label: this.rec.me.email, action, target, before, after, comment, created_at: this.now().toISOString(),
        };
        d.history.decisions.push(decision);
        this.record(d, `review.${action}`, { target, run_id, review_decision_id: decision.id });
    }

    private record(d: RecordedDocument, action: string, details: Record<string, unknown>) {
        const event: AuditEvent = {
            id: this.nextEvent++, occurred_at: this.now().toISOString(), actor_type: "user", actor_label: this.rec.me.email, action,
            resource_type: "document", resource_id: d.results.document.id, outcome: "success", details, request_id: null,
        };
        d.history.events.push(event);
    }
}
