import { useMemo, useState } from "react";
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
import { Confidence, ErrorAlert, PageTitle, ReasonChips } from "../components/common";
import { PageViewer, type Highlight } from "../components/PageViewer";
import { DocumentNotFoundPage } from "./MessagePages";

const COLORS = { flagged: "#d97706", ok: "#2563eb", done: "#16a34a" };

function FieldRow({ field, active, onFocus, onAction, busy }: {
    field: Field; active: boolean; busy: boolean;
    onFocus: () => void; onAction: (action: string, value?: string) => Promise<unknown>;
}) {
    const [editing, setEditing] = useState(false);
    const [value, setValue] = useState(field.final_value ?? field.value ?? "");
    const flagged = field.review_reasons.length > 0 && field.status === "pending";
    const done = field.status !== "pending";
    return (
        <Paper
            onMouseEnter={onFocus}
            onFocus={onFocus}
            data-testid={`field-${field.name}`}
            sx={{ p: 1.5, mb: 1, borderLeft: 4, borderLeftColor: done ? COLORS.done : flagged ? COLORS.flagged : "divider", bgcolor: active ? "action.hover" : undefined }}
        >
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 1 }}>
                <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                    <Typography variant="caption" color="text.secondary">
                        {field.name}{field.required ? " *" : ""} · {field.data_type}{field.page_number ? ` · page ${field.page_number}` : ""} · {field.status}
                    </Typography>
                    {editing ? (
                        <Box component="form" sx={{ display: "flex", gap: 1, mt: 0.5 }}
                            onSubmit={(e) => { e.preventDefault(); onAction("correct", value).then(() => setEditing(false), () => {}); }}>
                            <TextField size="small" fullWidth autoFocus value={value} onChange={(e) => setValue(e.target.value)}
                                placeholder={field.data_type === "date" ? "YYYY-MM-DD or DD.MM.YYYY" : undefined} slotProps={{ htmlInput: { "aria-label": `${field.name} value` } }} />
                            <Button type="submit" size="small" variant="contained" disabled={busy}>Save</Button>
                            <Button size="small" onClick={() => setEditing(false)}>Cancel</Button>
                        </Box>
                    ) : (
                        <Typography sx={{ fontFamily: "monospace", wordBreak: "break-all" }}>
                            {field.status === "rejected" ? <i>rejected</i> : (field.final_value ?? field.value ?? <i>not found</i>)}
                        </Typography>
                    )}
                    {field.status === "corrected" && <Typography variant="caption" color="text.secondary">predicted: {field.value ?? "none"}</Typography>}
                    {flagged && <Box sx={{ mt: 0.5 }}><ReasonChips reasons={field.review_reasons} /></Box>}
                </Box>
                <Confidence value={field.confidence} threshold={field.threshold} />
                {!editing && (
                    <ButtonGroup size="small" variant="text">
                        <Tooltip title="Confirm predicted value"><span><IconButton aria-label={`confirm ${field.name}`} disabled={busy || !field.value} onClick={() => { onAction("confirm").catch(() => {}); }}><CheckCircleIcon fontSize="small" /></IconButton></span></Tooltip>
                        <Tooltip title="Correct value"><IconButton aria-label={`correct ${field.name}`} disabled={busy} onClick={() => setEditing(true)}><EditIcon fontSize="small" /></IconButton></Tooltip>
                        <Tooltip title={field.required ? "Required fields cannot be rejected" : "Reject (field not present)"}><span><IconButton aria-label={`reject ${field.name}`} disabled={busy || field.required} onClick={() => { onAction("reject").catch(() => {}); }}><CloseIcon fontSize="small" /></IconButton></span></Tooltip>
                    </ButtonGroup>
                )}
            </Box>
        </Paper>
    );
}

export function ReviewWorkspacePage() {
    const { id = "" } = useParams();
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const [page, setPage] = useState(1);
    const [activeField, setActiveField] = useState<string | null>(null);
    const [rejectOpen, setRejectOpen] = useState(false);
    const [reason, setReason] = useState("");
    const [comment, setComment] = useState("");

    const results = useQuery({ queryKey: ["results", id], queryFn: () => api.get<Results>(`/documents/${id}/results`) });
    const pages = useQuery({ queryKey: ["pages", id], queryFn: () => api.get<Page[]>(`/documents/${id}/pages`) });
    const types = useQuery({ queryKey: ["document-types"], queryFn: () => api.get<Record<string, FieldSpec[]>>("/document-types"), staleTime: Infinity });
    const refresh = () => {
        queryClient.invalidateQueries({ queryKey: ["results", id] });
        queryClient.invalidateQueries({ queryKey: ["review-queue"] });
        queryClient.invalidateQueries({ queryKey: ["document", id] });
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
            color: f.status !== "pending" ? COLORS.done : f.review_reasons.length ? COLORS.flagged : COLORS.ok,
        })), [r, page, activeField]);

    if (isNotFound(results.error)) return <DocumentNotFoundPage />;
    if (results.error) return <ErrorAlert error={results.error} />;
    if (!r) return null;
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
            <ErrorAlert error={fieldAction.error ?? reclassify.error ?? approve.error ?? pages.error ?? types.error} />
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "minmax(0, 1.1fr) minmax(0, 1fr)" }, gap: 2, alignItems: "start" }}>
                <Box sx={{ position: { lg: "sticky" }, top: { lg: 80 } }}>
                    {pageList.length > 1 && (
                        <Tabs value={page} onChange={(_, v) => setPage(v)} sx={{ mb: 1 }}>
                            {pageList.map((p) => <Tab key={p.page_number} value={p.page_number} label={`Page ${p.page_number}`} />)}
                        </Tabs>
                    )}
                    {current?.has_image ? (
                        <PageViewer documentId={id} page={page} highlights={highlights} />
                    ) : (
                        <Box component="pre" sx={{ whiteSpace: "pre-wrap", fontSize: 12, bgcolor: "white", p: 2, border: 1, borderColor: "divider" }}>{current?.text}</Box>
                    )}
                    {current && <Typography variant="caption" color="text.secondary">
                        {current.method === "ocr" ? `OCR · mean word confidence ${((current.ocr_confidence ?? 0) * 100).toFixed(0)}%` : "Embedded PDF text layer"} ·
                        orange = flagged, blue = predicted, green = reviewed
                    </Typography>}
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
                        {docReasons.length > 0 && <Box sx={{ mt: 1 }}><ReasonChips reasons={docReasons} /></Box>}
                    </Paper>

                    {failedRules.length > 0 && (
                        <Alert severity="warning" sx={{ mb: 2 }}>
                            {failedRules.map((v) => <div key={`${v.rule_id}-${v.field_name}`}><b>{v.severity}</b> {v.message}</div>)}
                        </Alert>
                    )}

                    {r.fields.map((f) => (
                        <FieldRow key={`${f.id}-${f.status}-${f.final_value}`} field={f} active={activeField === f.name} busy={!inReview || fieldAction.isPending}
                            onFocus={() => { setActiveField(f.name); if (f.page_number && f.page_number !== page) setPage(f.page_number); }}
                            onAction={(action, value) => fieldAction.mutateAsync({ field: f, action, value })} />
                    ))}

                    {inReview && (
                        <Paper sx={{ p: 2, mt: 2 }}>
                            <TextField fullWidth size="small" label="Comment (optional, stored with the decision)" value={comment} onChange={(e) => setComment(e.target.value)} sx={{ mb: 1 }} />
                            <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: { xs: "wrap", md: "nowrap" } }}>
                                <Button variant="contained" color="success" disabled={unresolved.length > 0 || approve.isPending} onClick={() => approve.mutate()}>Approve</Button>
                                <Button color="error" onClick={() => setRejectOpen(true)}>Reject document</Button>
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
