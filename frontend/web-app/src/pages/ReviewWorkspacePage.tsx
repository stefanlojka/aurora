import { useMemo, useRef, useState, type ReactNode } from "react";
import {
    Alert, Box, Button, ButtonGroup, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, MenuItem, Paper,
    Tab, Tabs, TextField, Tooltip, Typography,
} from "@mui/material";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import EditIcon from "@mui/icons-material/Edit";
import CloseIcon from "@mui/icons-material/Close";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink, useNavigate, useParams } from "react-router";
import { api, isNotFound } from "../api/client";
import type { Field, FieldSpec, Page, Results } from "../api/types";
import { Confidence, ErrorAlert, KnownSupplier, Loading, PageTitle, ReasonChips, lastError, useWide } from "../components/common";
import { CUTOUT_WIDTH, PageCutout, PageViewer, type Highlight } from "../components/PageViewer";
import { DocumentNotFoundPage } from "./MessagePages";

const COLORS = { flagged: "#d97706", ok: "#2563eb", done: "#16a34a" };
/** Large enough for a finger. */
const TOUCH = { minHeight: { xs: 44, lg: 0 } };

const markColor = (f: Field) => f.status !== "pending" ? COLORS.done : f.review_reasons.length ? COLORS.flagged : COLORS.ok;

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

    const caption = (
        <Typography variant="caption" color="text.secondary">
            {field.name}{field.required ? (beside ? " *" : " · required") : ""} · {field.data_type}{field.page_number ? ` · page ${field.page_number}` : ""} · {field.status}
        </Typography>
    );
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
        <Typography sx={{ fontFamily: "monospace", wordBreak: "break-all" }}>
            {field.status === "rejected" ? <i>rejected</i> : (field.final_value ?? field.value ?? <i>not found</i>)}
        </Typography>
    );
    const predicted = field.status === "corrected" && <Typography variant="caption" color="text.secondary">predicted: {field.value ?? "none"}</Typography>;
    const confidence = <Confidence value={field.confidence} threshold={field.threshold} />;
    const look = { p: 1.5, mb: 1, borderLeft: 4, borderLeftColor: done ? COLORS.done : flagged ? COLORS.flagged : "divider", bgcolor: active ? "action.hover" : undefined };

    if (!beside) {
        // On a phone or tablet the page isn't beside the fields, so each one brings its own evidence.
        return (
            <Paper id={`field-${field.name}`} onFocus={onFocus} data-testid={`field-${field.name}`} sx={{ ...look, scrollMarginTop: 72 }}>
                <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1, mb: 1 }}>{caption}{confidence}</Box>
                {evidence}
                <Box sx={{ my: 1 }}>{editing ? form : shownValue}{predicted}{note}</Box>
                {/* They stay after the decision: the next field's buttons must not move under the finger. */}
                {field.review_reasons.length > 0 && <ReasonChips reasons={field.review_reasons} explain />}
                {!editing && (
                    <Box sx={{ display: "flex", gap: 1, mt: 1, maxWidth: CUTOUT_WIDTH, "& button": { ...TOUCH, flex: 1 } }}>
                        <Button variant="outlined" aria-label={`confirm ${field.name}`} disabled={busy || !field.value} onClick={confirm}>Confirm</Button>
                        <Button variant="outlined" aria-label={`correct ${field.name}`} disabled={busy} onClick={edit}>Correct</Button>
                        <Button variant="outlined" color="error" aria-label={`reject ${field.name}`} disabled={busy || field.required} onClick={reject}>Reject</Button>
                    </Box>
                )}
            </Paper>
        );
    }
    return (
        <Paper onMouseEnter={onFocus} onFocus={onFocus} data-testid={`field-${field.name}`} sx={look}>
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 1 }}>
                <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                    {caption}
                    {editing ? form : shownValue}
                    {predicted}
                    {note}
                    {flagged && <Box sx={{ mt: 0.5 }}><ReasonChips reasons={field.review_reasons} /></Box>}
                </Box>
                {confidence}
                {!editing && (
                    <ButtonGroup size="small" variant="text">
                        <Tooltip title="Confirm predicted value"><span><IconButton aria-label={`confirm ${field.name}`} disabled={busy || !field.value} onClick={confirm}><CheckCircleIcon fontSize="small" /></IconButton></span></Tooltip>
                        <Tooltip title="Correct value"><IconButton aria-label={`correct ${field.name}`} disabled={busy} onClick={edit}><EditIcon fontSize="small" /></IconButton></Tooltip>
                        <Tooltip title={field.required ? "Required fields cannot be rejected" : "Reject (field not present)"}><span><IconButton aria-label={`reject ${field.name}`} disabled={busy || field.required} onClick={reject}><CloseIcon fontSize="small" /></IconButton></span></Tooltip>
                    </ButtonGroup>
                )}
            </Box>
        </Paper>
    );
}

export function ReviewWorkspacePage() {
    const { id = "" } = useParams();
    return <ReviewWorkspace key={id} id={id} />; // another document starts afresh
}

function ReviewWorkspace({ id }: { id: string }) {
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const [page, setPage] = useState(1);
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
    const refresh = () => {
        for (const queryKey of [["results", id], ["document", id], ["history", id], ["review-queue"], ["documents"], ["overview"]]) {
            queryClient.invalidateQueries({ queryKey });
        }
    };

    const fieldAction = useMutation({
        mutationFn: ({ field, action, value }: { field: Field; action: string; value?: string }) =>
            api.post(`/documents/${id}/review/fields/${field.id}`, { action, value }),
        onSuccess: refresh,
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
                    <Typography variant="body2" color="text.secondary">No place on the page is marked for this field.</Typography>
                    <Button sx={{ ...TOUCH, flexShrink: 0 }} aria-label={`show page for ${f.name}`} onClick={() => showPage(f)}>Show page</Button>
                </Box>
            );
        }
        if (!f.review_reasons.length && !opened.includes(f.name)) {
            return <Button sx={TOUCH} aria-label={`show place of ${f.name}`} onClick={() => setOpened([...opened, f.name])}>Show place on the page</Button>;
        }
        return <PageCutout documentId={id} page={source} onOpen={() => showPage(f)} highlight={{ boxes: f.bboxes, label: f.name, active: true, color: markColor(f) }} />;
    };

    if (isNotFound(results.error)) return <DocumentNotFoundPage />;
    if (results.error) return <ErrorAlert error={results.error} />;
    if (!r) return <Loading />;
    const docType = r.document.document_type ?? r.prediction?.label ?? "";
    const unresolved = r.fields.filter((f) => f.status === "pending" && f.review_reasons.length > 0);
    const docReasons = r.run?.routing?.document_reasons ?? [];
    const inReview = r.document.status === "IN_REVIEW";
    const failedRules = r.validation.filter((v) => !v.passed && v.phase === "prediction");

    return (
        <>
            <PageTitle
                title={`Review: ${r.document.filename}`} tabTitle="Review"
                subtitle={<>Model {r.prediction?.model_version} · run #{r.run?.run_number} · <RouterLink to={`/documents/${id}`}>document details</RouterLink></>}
            />
            {!inReview && <Alert severity="info" sx={{ mb: 2 }}>This document is {r.document.status.toLowerCase()}; it is not awaiting review.</Alert>}
            <ErrorAlert error={lastError(fieldAction, reclassify, approve)} />
            <ErrorAlert error={pages.error ?? types.error} />
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1.1fr) minmax(0, 1fr)" }, gap: 2, alignItems: "start" }}>
                <Box ref={viewer} sx={{ position: { lg: "sticky" }, top: { lg: 80 }, scrollMarginTop: 72 }}>
                    {pageList.length > 1 && (
                        <Tabs value={page} onChange={(_, v) => setPage(v)} sx={{ mb: 1 }}>
                            {pageList.map((p) => <Tab key={p.page_number} value={p.page_number} label={`Page ${p.page_number}`} />)}
                        </Tabs>
                    )}
                    {current?.has_image ? (
                        <PageViewer documentId={id} page={page} highlights={highlights} reveal={cameFrom} />
                    ) : (
                        <Box component="pre" sx={{ whiteSpace: "pre-wrap", fontSize: 12, bgcolor: "white", p: 2, border: 1, borderColor: "divider" }}>{current?.text}</Box>
                    )}
                    {current && <Typography variant="caption" color="text.secondary">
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
                    <Paper sx={{ p: 2, mb: 2 }}>
                        <Box sx={{ display: "flex", gap: 2, alignItems: "center", flexWrap: "wrap" }}>
                            <TextField select size="small" label="Document type" value={docType} sx={{ minWidth: 220 }}
                                disabled={!inReview || reclassify.isPending}
                                onChange={(e) => reclassify.mutate(e.target.value)}>
                                {Object.keys(types.data ?? { [docType]: [] }).map((t) => <MenuItem key={t} value={t}>{t}</MenuItem>)}
                            </TextField>
                            {r.prediction && <Box><Typography variant="caption" color="text.secondary">model confidence</Typography><Confidence value={r.prediction.confidence} threshold={r.prediction.threshold} /></Box>}
                        </Box>
                        {r.prediction && (
                            <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 1 }}>
                                {Object.entries(r.prediction.probabilities).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${(v * 100).toFixed(1)}%`).join(" · ")}
                            </Typography>
                        )}
                        {docReasons.length > 0 && <Box sx={{ mt: 1 }}><ReasonChips reasons={docReasons} explain={!beside} /></Box>}
                    </Paper>

                    {failedRules.length > 0 && (
                        <Alert severity="warning" sx={{ mb: 2 }}>
                            {failedRules.map((v) => <div key={`${v.rule_id}-${v.field_name}`}><b>{v.severity}</b> {v.message}</div>)}
                        </Alert>
                    )}

                    {r.fields.map((f) => (
                        <FieldRow key={`${f.id}-${f.status}-${f.final_value}`} field={f} active={activeField === f.name} busy={!inReview || fieldAction.isPending}
                            evidence={beside ? null : evidence(f)} note={<KnownSupplier field={f} routing={r.run?.routing} />}
                            // Without the page beside it, the page is out of sight, and changing it there would move the fields.
                            onFocus={() => { setActiveField(f.name); if (beside && f.page_number && f.page_number !== page) setPage(f.page_number); }}
                            onAction={(action, value) => fieldAction.mutateAsync({ field: f, action, value })} />
                    ))}

                    {inReview && (
                        <Paper sx={{ p: 2, mt: 2 }}>
                            <TextField fullWidth size="small" label="Comment (optional, stored with the decision)" value={comment} onChange={(e) => setComment(e.target.value)} sx={{ mb: 1 }} />
                            <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: { xs: "wrap", md: "nowrap" } }}>
                                <Button variant="contained" color="success" sx={TOUCH} disabled={unresolved.length > 0 || approve.isPending} onClick={() => approve.mutate()}>Approve</Button>
                                <Button color="error" sx={TOUCH} onClick={() => { reject.reset(); setRejectOpen(true); }}>Reject document</Button>
                                {unresolved.length > 0 && <Typography variant="caption" color="text.secondary">{unresolved.length} flagged field(s) still need a decision</Typography>}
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
