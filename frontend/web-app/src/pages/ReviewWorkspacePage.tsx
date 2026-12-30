import { useMemo, useRef, useState, type ReactNode } from "react";
import {
    Alert, AlertTitle, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Link, MenuItem, Paper,
    Tab, Tabs, TextField, Tooltip, Typography,
} from "@mui/material";
import CheckIcon from "@mui/icons-material/Check";
import EditIcon from "@mui/icons-material/Edit";
import CloseIcon from "@mui/icons-material/Close";
import ZoomInIcon from "@mui/icons-material/ZoomIn";
import ZoomOutIcon from "@mui/icons-material/ZoomOut";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink, useNavigate, useParams } from "react-router";
import { api, isNotFound } from "../api/client";
import type { Field, FieldSpec, Page, Results, Suggestion, Suggestions } from "../api/types";
import { MONO } from "../theme";
import { humanize, Confidence, ErrorAlert, KnownSupplier, Loading, PageTitle, ReasonChips, TypeShown, lastError, useWide } from "../components/common";
import { CUTOUT_WIDTH, PageCutout, PageViewer, type Highlight } from "../components/PageViewer";
import { DocumentNotFoundPage } from "./MessagePages";

const COLORS = { flagged: "#d97706", error: "#dc2626", ok: "#2563eb", done: "#16a34a" };
const hasError = (f: Field) => f.review_reasons.some((r) => r.code.includes("error") || r.code.includes("invalid"));
/** Large enough for a finger. */
const TOUCH = { minHeight: { xs: 44, lg: 0 } };

const markColor = (f: Field) => f.status !== "pending" ? COLORS.done : hasError(f) ? COLORS.error : f.review_reasons.length ? COLORS.flagged : COLORS.ok;

function FieldRow({ field, active, onFocus, onAction, busy, evidence, note }: {
    field: Field; active: boolean; busy: boolean; evidence: ReactNode; note: ReactNode;
    onFocus: () => void; onAction: (action: string, value?: string) => Promise<unknown>;
}) {
    const beside = useWide("lg");
    const [editing, setEditing] = useState(false);
    const [value, setValue] = useState("");
    const edit = () => { setValue(field.final_value ?? field.value ?? ""); setEditing(true); };
    const flagged = field.review_reasons.length > 0 && field.status === "pending";
    const done = field.status !== "pending";
    const confirm = () => { onAction("confirm").catch(() => {}); };
    const reject = () => { onAction("reject").catch(() => {}); };

    const meta = `${field.name}${field.required ? " · required" : ""}${field.page_number ? ` · p. ${field.page_number}` : ""}`;
    const decided = done && <Chip size="small" label={field.status} color={field.status === "rejected" ? "default" : "success"} sx={{ height: 18, fontSize: "0.6875rem", "& .MuiChip-label": { px: 0.75 } }} />;
    const form = (
        <Box component="form" sx={{ display: "flex", gap: 1, mt: 0.5, flexWrap: { xs: "wrap", md: "nowrap" } }}
            onSubmit={(e) => { e.preventDefault(); onAction("correct", value).then(() => setEditing(false), () => {}); }}>
            <TextField size="small" fullWidth autoFocus value={value} onChange={(e) => setValue(e.target.value)}
                placeholder={field.data_type === "date" ? "YYYY-MM-DD or DD.MM.YYYY" : undefined} slotProps={{ htmlInput: { "aria-label": `${field.name} value` } }} />
            <Button type="submit" size="small" variant="contained" disabled={busy} sx={TOUCH}>Save</Button>
            <Button size="small" onClick={() => setEditing(false)} sx={TOUCH}>Cancel</Button>
        </Box>
    );
    const shownValue = (
        <Typography sx={{ fontSize: "1.125rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", wordBreak: "break-all", mt: 0.25 }}>
            {field.status === "rejected" ? <i>rejected</i> : (field.final_value ?? field.value ?? <i>not found</i>)}
        </Typography>
    );
    const predicted = field.status === "corrected" && <Typography variant="caption" color="textSecondary">predicted: {field.value ?? "none"}</Typography>;
    const confidence = <Confidence value={field.confidence} threshold={field.threshold} />;
    const look = {
        px: 2.5, py: 1.625, pl: done || flagged ? 2.25 : 2.5, mb: 1, borderRadius: 2, borderLeftWidth: done || flagged ? 4 : 1, borderLeftColor: done ? COLORS.done : flagged ? markColor(field) : "divider",
        bgcolor: active ? "#f7f9ff" : flagged ? (hasError(field) ? "#fef6f6" : "#fffbf3") : undefined, borderColor: active ? "#c9d3f5" : undefined, transition: "background-color .15s, border-color .15s",
    };

    if (!beside) {
        // On a phone or tablet the page isn't beside the fields, so each one brings its own evidence.
        return (
            <Paper id={`field-${field.name}`} onFocus={onFocus} data-testid={`field-${field.name}`} sx={{ ...look, scrollMarginTop: 72 }}>
                <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 1 }}>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, minWidth: 0 }}><Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>{humanize(field.name)}</Typography>{decided}</Box>{confidence}
                </Box>
                <Typography variant="caption" color="textSecondary" component="div" noWrap sx={{ mb: 1, fontFamily: MONO, fontSize: "0.6875rem" }}>{meta}</Typography>
                {evidence}
                <Box sx={{ my: 1 }}>{editing ? form : shownValue}{predicted}{note}</Box>
                {/* They stay after the decision: the next field's buttons must not move under the finger. */}
                {field.review_reasons.length > 0 && <ReasonChips reasons={field.review_reasons} explain />}
                {!editing && (
                    <Box sx={{ display: "flex", gap: 1, mt: 1, maxWidth: CUTOUT_WIDTH, "& button": { ...TOUCH, flex: 1 } }}>
                        <Button variant="contained" disableElevation aria-label={`confirm ${field.name}`} disabled={busy || !field.value} onClick={confirm}>Confirm</Button>
                        <Button variant="outlined" aria-label={`correct ${field.name}`} disabled={busy} onClick={edit}>Correct</Button>
                        <Button variant="outlined" color="error" sx={{ "&.Mui-disabled": { borderColor: "#c4cad4", color: "#3d4656", opacity: 0.45 } }} aria-label={`reject ${field.name}`} disabled={busy || field.required} onClick={reject}>Reject</Button>
                    </Box>
                )}
            </Paper>
        );
    }
    // One row: what the field is, its value, and the three decisions. Reasons, notes and the editor go below it.
    const iconButtons = {
        "& .MuiIconButton-root": { width: 36, height: 36, borderRadius: 1.5, border: 1, borderColor: "#c4cad4", color: "#1f2633", bgcolor: "#fff", "&:hover": { bgcolor: "#f3f5f9" } },
        "& .MuiIconButton-root.Mui-disabled": { color: "#1f2633", borderColor: "#c4cad4", bgcolor: "#fff", opacity: 0.4, cursor: "not-allowed", pointerEvents: "auto" },
        "& .confirm": { borderColor: "primary.main", color: "primary.main", "&:hover": { bgcolor: "primary.main", color: "#fff" }, "&.Mui-disabled": { borderColor: "primary.main", color: "primary.main", opacity: 0.4 } },
    };
    return (
        <Paper onMouseEnter={onFocus} onFocus={onFocus} data-testid={`field-${field.name}`} sx={{ ...look, px: 2, py: 1.25, pl: done || flagged ? 1.75 : 2, mb: 1 }}>
            <Box sx={{ display: "grid", gridTemplateColumns: "minmax(0, 0.9fr) minmax(0, 1.1fr) auto", columnGap: 3, alignItems: "center" }}>
                <Box sx={{ minWidth: 0 }}>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, minWidth: 0 }}>
                        <Typography variant="body2" component="div" noWrap sx={{ fontWeight: 600, lineHeight: 1.35 }}>{humanize(field.name)}{field.required ? " *" : ""}</Typography>
                        {decided}
                    </Box>
                    {/* One line in every card, so that the rows are the same height. */}
                    <Typography variant="caption" color="textSecondary" component="div" noWrap sx={{ lineHeight: 1.4 }}>
                        <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.6875rem" }}>{field.name}</Box>{field.page_number ? ` · p. ${field.page_number}` : ""}
                    </Typography>
                </Box>
                <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ fontSize: "1.0625rem", fontWeight: 600, lineHeight: 1.3, fontVariantNumeric: "tabular-nums", overflowWrap: "anywhere" }}>
                        {field.status === "rejected" ? <i>rejected</i> : (field.final_value ?? field.value ?? <i>not found</i>)}
                    </Typography>
                    <Box sx={{ mt: 0.25 }}>{confidence}</Box>
                </Box>
                <Box sx={{ display: "flex", gap: 0.75, visibility: editing ? "hidden" : undefined, ...iconButtons }}>
                    <Tooltip title="Confirm predicted value"><span><IconButton className="confirm" aria-label={`confirm ${field.name}`} disabled={busy || !field.value} onClick={confirm}><CheckIcon fontSize="small" /></IconButton></span></Tooltip>
                    <Tooltip title="Correct value"><span><IconButton aria-label={`correct ${field.name}`} disabled={busy} onClick={edit}><EditIcon fontSize="small" /></IconButton></span></Tooltip>
                    <Tooltip title={field.required ? "Required fields cannot be rejected" : "Reject (field not present)"}><span><IconButton aria-label={`reject ${field.name}`} disabled={busy || field.required} onClick={reject}><CloseIcon fontSize="small" /></IconButton></span></Tooltip>
                </Box>
            </Box>
            {(editing || predicted || note || flagged) && (
                <Box sx={{ mt: 0.75 }}>
                    {editing && form}
                    {predicted}
                    {note}
                    {flagged && <Box sx={{ mt: 0.5 }}><ReasonChips reasons={field.review_reasons} /></Box>}
                </Box>
            )}
        </Paper>
    );
}

export function ReviewWorkspacePage() {
    const { id = "" } = useParams();
    return <ReviewWorkspace key={id} id={id} />; // another document starts afresh
}

/** Offers to ask the connected language model, and says what came of it. */
function SuggestionsPanel({ state, busy, onAsk }: { state: Suggestions & { recorded_on?: string }; busy: boolean; onAsk: () => void }) {
    const { status, items, model, service, external, type_open: typeOpen } = state;
    const asked = state.asked.filter((name) => name !== "document_type");
    const askType = asked.length < state.asked.length;
    const open = items.length + (typeOpen ? 1 : 0);
    const what = [askType && "the document type", asked.length > 0 && `values for ${asked.length} field(s)`].filter(Boolean).join(" and ");
    if (status === "none" && state.asked.length === 0) return null; // nothing is missing or in doubt
    // Only in the public demo, which replays an answer (ADR 0016).
    const sent = state.recorded_on
        ? `It is only this demo's example, recorded on ${state.recorded_on}, and nothing is sent. In AURORA you connect a model of your choice, local or from a provider, and the document's whole text goes there.`
        : `The document's whole text is sent to ${external ? `${service}, a service outside this computer` : `${service} on this computer`}.`;
    const ask = <Button variant="outlined" size="small" disabled={busy} onClick={onAsk} sx={{ ...TOUCH, flexShrink: 0 }}>{status === "failed" ? "Ask again" : !askType ? "Suggest values" : asked.length ? "Suggest type and values" : "Suggest type"}</Button>;
    return (
        <Paper component="section" aria-label="Suggestions" sx={{ p: 2, mb: 2, display: "flex", gap: 2, alignItems: "center", justifyContent: "space-between", flexWrap: { xs: "wrap", md: "nowrap" } }}>
            <Box aria-live="polite">
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                    {status === "none" && "Suggestions from a language model"}
                    {status === "waiting" && `Waiting for ${model}`}
                    {status === "failed" && `No suggestions: ${state.error}`}
                    {status === "ready" && (open ? `${open} suggestion(s) need your decision` : "No open suggestions")}
                </Typography>
                <Typography variant="body2" color="textSecondary">
                    {(status === "none" || status === "failed") && `${model} can suggest ${what}: they are missing or in doubt. ${sent}`}
                    {status === "waiting" && "You can go on reviewing meanwhile."}
                    {status === "ready" && (typeOpen ? `${model} can be wrong. Decide about the document type first: the fields depend on it.` : items.length ? `${model} can be wrong. Compare each value with the page before you use it.` : `${model} has nothing to add to what is decided.`)}
                </Typography>
            </Box>
            {(status === "none" || status === "failed") && ask}
            {status === "waiting" && <CircularProgress size={20} aria-label="waiting for suggestions" />}
        </Paper>
    );
}

const LONG_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** One value to use, or two to choose from if the page leaves a doubt about it. */
function Suggested({ field, suggestion, busy, onUse }: { field: Field; suggestion: Suggestion; busy: boolean; onUse: (value: string) => void }) {
    const { value, other, doubt, printed, page } = suggestion;
    if (other) {
        const isDate = doubt === "date_order";
        return (
            <Box data-testid={`suggestion-${field.name}`} sx={{ mt: 0.5, px: 1.25, py: 0.75, borderRadius: 1.5, bgcolor: "#f3eefc" }}>
                <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>
                    {isDate
                        ? <>Language model suggests <b>{printed}</b> (p. {page}). The document doesn't show whether day or month comes first.</>
                        : <>Language model suggests <b>{value}</b> (p. {page}). A second reading of the page has <b>{other}</b>. Compare the letters with the page.</>}
                </Typography>
                <Box sx={{ mt: 0.75, display: "flex", gap: 1, flexWrap: "wrap" }}>
                    {[value, other].map((choice) => {
                        const label = isDate ? LONG_DATE.format(new Date(`${choice}T00:00:00Z`)) : choice;
                        return <Button key={choice} size="small" variant="outlined" sx={{ ...TOUCH, bgcolor: "#fff", textTransform: "none" }} disabled={busy} aria-label={`use ${label} for ${field.name}`} onClick={() => onUse(choice)}>{label}</Button>;
                    })}
                </Box>
            </Box>
        );
    }
    return (
        <Box data-testid={`suggestion-${field.name}`} sx={{ mt: 0.5, px: 1.25, py: 0.75, borderRadius: 1.5, bgcolor: "#f3eefc", display: "flex", gap: 1, alignItems: "center", justifyContent: "space-between" }}>
            <Typography variant="body2" sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
                Language model suggests <b>{value}</b> (p. {page})
            </Typography>
            <Button size="small" variant="outlined" sx={{ ...TOUCH, flexShrink: 0, bgcolor: "#fff" }} disabled={busy} aria-label={`use suggestion for ${field.name}`} onClick={() => onUse(value)}>Use</Button>
        </Box>
    );
}

function SuggestedType({ current, suggestion, busy, onDecide }: { current: string; suggestion: string; busy: boolean; onDecide: (type: string) => void }) {
    return (
        <Box data-testid="suggestion-type" sx={{ mt: 1.5, px: 1.25, py: 0.75, borderRadius: 1.5, bgcolor: "#f3eefc", display: "flex", gap: 1, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
            <Typography variant="body2">Language model suggests <b>{humanize(suggestion)}</b></Typography>
            <Box sx={{ display: "flex", gap: 1 }}>
                <Button size="small" variant="outlined" sx={{ ...TOUCH, bgcolor: "#fff" }} disabled={busy} aria-label="use suggested type" onClick={() => onDecide(suggestion)}>Use</Button>
                <Button size="small" sx={TOUCH} disabled={busy} onClick={() => onDecide(current)}>Keep {humanize(current)}</Button>
            </Box>
        </Box>
    );
}

const ZOOMS = [0.75, 1, 1.25, 1.5, 2, 2.5];

/** Smaller, larger, and back to the pane's width. */
function ZoomControls({ zoom, onChange }: { zoom: number; onChange: (zoom: number) => void }) {
    const at = ZOOMS.indexOf(zoom);
    return (
        <Box role="group" aria-label="Zoom" sx={{ display: "flex", alignItems: "center", gap: 0.25, flexShrink: 0 }}>
            <Tooltip title="Zoom out"><span><IconButton size="small" aria-label="zoom out" disabled={at <= 0} onClick={() => onChange(ZOOMS[at - 1])}><ZoomOutIcon fontSize="small" /></IconButton></span></Tooltip>
            <Typography variant="body2" aria-live="polite" sx={{ width: "3.2em", textAlign: "center", fontVariantNumeric: "tabular-nums" }}>{Math.round(zoom * 100)}%</Typography>
            <Tooltip title="Zoom in"><span><IconButton size="small" aria-label="zoom in" disabled={at >= ZOOMS.length - 1} onClick={() => onChange(ZOOMS[at + 1])}><ZoomInIcon fontSize="small" /></IconButton></span></Tooltip>
            <Box aria-hidden sx={{ width: "1px", height: 20, bgcolor: "divider", mx: 0.75 }} />
            <Button size="small" color="inherit" aria-pressed={zoom === 1} onClick={() => onChange(1)} sx={{ minWidth: 0, px: 1, color: "#3d4656", "&[aria-pressed=true]": { bgcolor: "#eef1f8" } }}>Fit width</Button>
        </Box>
    );
}

function ReviewWorkspace({ id }: { id: string }) {
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const [page, setPage] = useState(1);
    const [zoom, setZoom] = useState(1);
    const [activeField, setActiveField] = useState<string | null>(null);
    const beside = useWide("lg");
    const viewer = useRef<HTMLDivElement>(null);
    // Without the page beside the fields: the ones whose cut-out was asked for, and the one to go back to from the whole page.
    const [opened, setOpened] = useState<string[]>([]);
    const [cameFrom, setCameFrom] = useState<{ name: string } | null>(null);
    const [rejectOpen, setRejectOpen] = useState(false);
    const [reason, setReason] = useState("");
    const [comment, setComment] = useState("");

    const results = useQuery({ queryKey: ["results", id], queryFn: () => api.get<Results>(`/documents/${id}/results`) });
    const pages = useQuery({ queryKey: ["pages", id], queryFn: () => api.get<Page[]>(`/documents/${id}/pages`) });
    const types = useQuery({ queryKey: ["document-types"], queryFn: () => api.get<Record<string, FieldSpec[]>>("/document-types"), staleTime: Infinity });
    const suggestions = useQuery({
        queryKey: ["suggestions", id],
        queryFn: () => api.get<Suggestions>(`/documents/${id}/review/suggestions`),
        refetchInterval: (query) => (query.state.data?.status === "waiting" ? 2000 : false),
    });
    const refresh = () => {
        for (const queryKey of [["results", id], ["suggestions", id], ["document", id], ["history", id], ["review-queue"], ["documents"], ["overview"]]) {
            queryClient.invalidateQueries({ queryKey });
        }
    };

    const fieldAction = useMutation({
        mutationFn: ({ field, action, value }: { field: Field; action: string; value?: string }) =>
            api.post(`/documents/${id}/review/fields/${field.id}`, { action, value }),
        onSuccess: refresh,
    });
    const ask = useMutation({
        mutationFn: () => api.post<Suggestions>(`/documents/${id}/review/suggestions`),
        onSuccess: (state) => queryClient.setQueryData(["suggestions", id], state),
    });
    const reclassify = useMutation({
        mutationFn: (documentType: string) => api.post(`/documents/${id}/review/classification`, { document_type: documentType }),
        onSuccess: refresh,
    });
    const approve = useMutation({
        mutationFn: () => api.post(`/documents/${id}/review/approve`, { comment: comment || null }),
        onSuccess: () => { refresh(); navigate(`/documents/${id}`); },
    });
    const reject = useMutation({
        mutationFn: () => api.post(`/documents/${id}/review/reject`, { reason }),
        onSuccess: () => { refresh(); navigate("/review"); },
    });

    const r = results.data;
    const pageList = pages.data ?? [];
    const current = pageList.find((p) => p.page_number === page);
    const highlights = useMemo<Highlight[]>(() => (r?.fields ?? [])
        .filter((f) => f.page_number === page && f.bboxes?.length)
        .map((f) => ({
            boxes: f.bboxes ?? [],
            label: f.name,
            active: f.name === activeField,
            color: markColor(f),
        })), [r, page, activeField]);

    const showPage = (f: Field) => {
        setActiveField(f.name);
        if (f.page_number) setPage(f.page_number);
        setCameFrom({ name: f.name });
        viewer.current?.scrollIntoView();
    };
    const evidence = (f: Field) => {
        const source = pageList.find((p) => p.page_number === f.page_number);
        if (!source?.has_image || !f.bboxes?.length) {
            return (
                <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 1 }}>
                    <Typography variant="body2" color="textSecondary">No place on the page is marked for this field.</Typography>
                    <Button sx={{ ...TOUCH, flexShrink: 0 }} aria-label={`show page for ${f.name}`} onClick={() => showPage(f)}>Show page</Button>
                </Box>
            );
        }
        if (!f.review_reasons.length && !opened.includes(f.name)) {
            return <Button size="small" sx={{ ...TOUCH, ml: -1, my: 0.5, alignSelf: "flex-start" }} aria-label={`show place of ${f.name}`} onClick={() => setOpened([...opened, f.name])}>Show place on the page</Button>;
        }
        return <PageCutout documentId={id} page={source} onOpen={() => showPage(f)} highlight={{ boxes: f.bboxes, label: f.name, active: true, color: markColor(f) }} />;
    };

    if (isNotFound(results.error)) return <DocumentNotFoundPage />;
    if (results.error) return <ErrorAlert error={results.error} />;
    if (!r) return <Loading />;
    const docType = r.document.document_type ?? r.prediction?.label ?? "";
    const suggested = new Map((suggestions.data?.items ?? []).map((s) => [s.field, s]));
    const flagged = r.fields.filter((f) => f.status === "pending" && f.review_reasons.length > 0);
    const unresolved = r.fields.filter((f) => flagged.includes(f) || (f.status === "pending" && suggested.has(f.name)));
    const docReasons = r.run?.routing?.document_reasons ?? [];
    const inReview = r.document.status === "IN_REVIEW";
    const typeOpen = inReview && Boolean(suggestions.data?.type_open);
    const failedRules = r.validation.filter((v) => !v.passed && v.phase === "prediction");

    return (
        <>
            <PageTitle
                eyebrow="Review" title={r.document.filename} tabTitle="Review"
                subtitle={<>Model {r.prediction?.model_version} · run #{r.run?.run_number} · <Link component={RouterLink} to={`/documents/${id}`}>document details</Link></>}
            />
            {!inReview && <Alert severity="info" sx={{ mb: 2 }}>This document is {r.document.status.toLowerCase()}; it is not awaiting review.</Alert>}
            <ErrorAlert error={lastError(fieldAction, ask, reclassify, approve)} />
            <ErrorAlert error={pages.error ?? types.error ?? suggestions.error} />
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1.1fr) minmax(0, 1fr)" }, gap: 2, alignItems: "start" }}>
                <Box ref={viewer} sx={{ position: { lg: "sticky" }, top: { lg: 24 }, scrollMarginTop: 72, order: { xs: 2, lg: 0 } }}>
                    <Paper sx={{ overflow: "hidden" }}>
                        <Box sx={{ display: "flex", alignItems: "center", gap: 1, pl: 2, pr: 1, minHeight: 48, borderBottom: 1, borderColor: "divider" }}>
                            {pageList.length > 1 ? (
                                <Tabs value={page} onChange={(_, v) => setPage(v)} variant="scrollable" sx={{ flexGrow: 1, minWidth: 0, minHeight: 48, "& .MuiTab-root": { minHeight: 48 } }}>
                                    {pageList.map((p) => <Tab key={p.page_number} value={p.page_number} label={`Page ${p.page_number}`} />)}
                                </Tabs>
                            ) : (
                                <Typography variant="body2" sx={{ flexGrow: 1, fontWeight: 600 }}>Page {page}</Typography>
                            )}
                            {current?.has_image && <ZoomControls zoom={zoom} onChange={setZoom} />}
                        </Box>
                        {/* Beside the fields, a zoomed page scrolls in its own frame; above them, with the window. */}
                        <Box sx={{ bgcolor: "#e9ecf2", p: { xs: 1, md: 1.25 }, overflow: "auto", maxHeight: beside ? "calc(100vh - 200px)" : undefined }}>
                            {current?.has_image ? (
                                <Box sx={{ width: `${zoom * 100}%`, mx: "auto", boxShadow: "0 1px 3px rgba(16, 24, 40, 0.12), 0 4px 12px -4px rgba(16, 24, 40, 0.10)" }}>
                                    <PageViewer documentId={id} page={page} highlights={highlights} reveal={cameFrom} />
                                </Box>
                            ) : (
                                <Box component="pre" sx={{ whiteSpace: "pre-wrap", fontSize: 12, bgcolor: "white", p: 2, m: 0 }}>{current?.text}</Box>
                            )}
                        </Box>
                    </Paper>
                    {current && <Typography variant="caption" color="textSecondary" component="div" sx={{ mt: 1 }}>
                        {current.method === "ocr" ? `OCR · mean word confidence ${((current.ocr_confidence ?? 0) * 100).toFixed(0)}%` : "Embedded PDF text layer"} ·
                        orange = flagged, blue = predicted, green = reviewed
                    </Typography>}
                    {!beside && cameFrom && (
                        // In view however tall the page is.
                        <Button fullWidth variant="outlined" sx={{ ...TOUCH, mt: 1, position: "sticky", bottom: 8, bgcolor: "background.paper", "&:hover": { bgcolor: "background.paper" } }}
                            onClick={() => { document.getElementById(`field-${cameFrom.name}`)?.scrollIntoView(); setCameFrom(null); }}>
                            Back to {cameFrom.name}
                        </Button>
                    )}
                </Box>

                <Box>
                    <Paper sx={{ p: 2.5, mb: 2 }}>
                        <Box sx={{ display: "flex", gap: 3, alignItems: "center", flexWrap: "wrap" }}>
                            <TextField select size="small" label="Document type" value={docType} sx={{ minWidth: 220 }}
                                disabled={!inReview || reclassify.isPending}
                                onChange={(e) => reclassify.mutate(e.target.value)}>
                                {Object.keys(types.data ?? { [docType]: [] }).map((t) => <MenuItem key={t} value={t}>{humanize(t)}</MenuItem>)}
                            </TextField>
                            {r.prediction && <Box><Typography variant="overline" component="div">Model confidence</Typography><Confidence value={r.prediction.confidence} threshold={r.prediction.threshold} /><TypeShown routing={r.run?.routing} /></Box>}
                        </Box>
                        {r.prediction && (
                            <Typography variant="caption" color="textSecondary" component="div" sx={{ mt: 1.5 }}>
                                {Object.entries(r.prediction.probabilities).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${humanize(k)} ${(v * 100).toFixed(1)}%`).join(" · ")}
                            </Typography>
                        )}
                        {typeOpen && <SuggestedType current={docType} suggestion={suggestions.data!.document_type!} busy={reclassify.isPending} onDecide={(type) => reclassify.mutate(type)} />}
                        {inReview && !r.document.document_type && suggestions.data?.document_type === docType && (
                            <Typography variant="body2" color="textSecondary" sx={{ mt: 1 }}>The language model names the same type.</Typography>
                        )}
                        {docReasons.length > 0 && <Box sx={{ mt: 1 }}><ReasonChips reasons={docReasons} explain={!beside} /></Box>}
                    </Paper>

                    {failedRules.length > 0 && (
                        <Alert severity={failedRules.some((v) => v.severity === "error") ? "error" : "warning"} sx={{ mb: 2, py: 0.75, px: 1.75, fontSize: "0.8125rem", lineHeight: 1.5, border: 0, borderLeft: "3px solid", borderLeftColor: failedRules.some((v) => v.severity === "error") ? "#dc2626" : "#d97706", "& .MuiAlert-icon": { py: 0.75, mr: 1.25, fontSize: 20 }, borderRadius: 1.5, "& .MuiAlert-message": { py: 0.5 } }}>
                            <AlertTitle sx={{ fontWeight: 650, fontSize: "0.875rem", mb: 0.25 }}>{failedRules.length === 1 ? "A check failed" : `${failedRules.length} checks failed`}</AlertTitle>
                            {failedRules.map((v) => <div key={`${v.rule_id}-${v.field_name}`}><b>{v.severity === "error" ? "Error:" : "Warning:"}</b> {v.message}</div>)}
                        </Alert>
                    )}

                    {inReview && suggestions.data?.available && (
                        <SuggestionsPanel state={suggestions.data} busy={ask.isPending} onAsk={() => ask.mutate()} />
                    )}

                    {r.fields.map((f) => (
                        <FieldRow key={f.id} field={f} active={activeField === f.name} busy={!inReview || fieldAction.isPending}
                            evidence={beside ? null : evidence(f)} note={<>
                                <KnownSupplier field={f} routing={r.run?.routing} />
                                {f.status === "pending" && suggested.has(f.name) && (
                                    <Suggested field={f} suggestion={suggested.get(f.name)!} busy={!inReview || fieldAction.isPending}
                                        onUse={(value) => fieldAction.mutate({ field: f, action: "correct", value })} />
                                )}
                            </>}
                            // Without the page beside it, the page is out of sight, and changing it there would move the fields.
                            onFocus={() => {
                                setActiveField(f.name);
                                const at = f.page_number ?? suggested.get(f.name)?.page;
                                if (beside && at && at !== page) setPage(at);
                            }}
                            onAction={(action, value) => fieldAction.mutateAsync({ field: f, action, value })} />
                    ))}

                    {inReview && (
                        <Paper sx={{ p: 2.5, mt: 2 }}>
                            <TextField fullWidth size="small" label="Comment (optional, stored with the decision)" value={comment} onChange={(e) => setComment(e.target.value)} sx={{ mb: 1.5 }} />
                            <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: { xs: "wrap", md: "nowrap" } }}>
                                <Button variant="contained" data-testid="approve" sx={TOUCH} disabled={typeOpen || unresolved.length > 0 || approve.isPending} onClick={() => approve.mutate()}>Approve</Button>
                                <Button color="error" sx={TOUCH} onClick={() => { reject.reset(); setRejectOpen(true); }}>Reject document</Button>
                                {typeOpen && <Typography variant="caption" color="textSecondary">The document type still needs a decision</Typography>}
                                {!typeOpen && unresolved.length > 0 && <Typography variant="caption" color="textSecondary">{unresolved.length}{unresolved.length === flagged.length ? " flagged" : ""} field(s) still need a decision</Typography>}
                            </Box>
                        </Paper>
                    )}
                </Box>
            </Box>

            <Dialog open={rejectOpen} onClose={() => setRejectOpen(false)}>
                <DialogTitle>Reject document</DialogTitle>
                <DialogContent>
                    {r.approved && (
                        <Alert severity="warning" sx={{ mb: 1 }}>
                            An approved result of this document is available to other systems. Rejecting withdraws it. Systems that ask AURORA for changes learn this the next time they ask; others may go on using the copy they fetched.
                        </Alert>
                    )}
                    <TextField fullWidth autoFocus label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} sx={{ mt: 1 }} />
                    <ErrorAlert error={reject.error} />
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => setRejectOpen(false)}>Cancel</Button>
                    <Button color="error" disabled={reason.trim().length < 3 || reject.isPending} onClick={() => reject.mutate()}>Reject</Button>
                </DialogActions>
            </Dialog>
        </>
    );
}
