import { Fragment, useState } from "react";
import {
    Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Tab, Table, TableBody,
    TableCell, TableContainer, TableHead, TableRow, Tabs, TextField, Typography,
} from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink, useNavigate, useParams } from "react-router";
import { api, isNotFound } from "../api/client";
import type { DocumentDetail, History, Page, Results } from "../api/types";
import { humanize, Confidence, Details, ErrorAlert, Fact, KnownSupplier, Loading, NOWRAP, PROCESSING, PageTitle, ReasonChips, StatusChip, TypeShown, formatDate, lastError } from "../components/common";
import { PageViewer } from "../components/PageViewer";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import { MONO } from "../theme";
import CheckIcon from "@mui/icons-material/Check";
import { useAuth } from "../auth/AuthContext";
import { DocumentNotFoundPage } from "./MessagePages";

const DATE = { ...NOWRAP, color: "text.secondary", fontSize: "0.8125rem" };

async function download(id: string, filename: string) {
    const blob = await api.blob(`/documents/${id}/content`);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000); // a browser may start reading it later
}

export function DocumentDetailPage() {
    const { id = "" } = useParams();
    return <DocumentDetailView key={id} id={id} />; // another document starts afresh
}

function DocumentDetailView({ id }: { id: string }) {
    const { can } = useAuth();
    const navigate = useNavigate();
    const queryClient = useQueryClient();
    const [tab, setTab] = useState(0);
    const [deleteOpen, setDeleteOpen] = useState(false);
    const [deleteReason, setDeleteReason] = useState("");

    const detail = useQuery({
        queryKey: ["document", id],
        queryFn: () => api.get<DocumentDetail>(`/documents/${id}`),
        refetchInterval: (q) => (q.state.data && PROCESSING.includes(q.state.data.document.status) ? 1_500 : false),
    });
    const status = detail.data?.document.status;
    const runId = detail.data?.document.current_run_id;
    const results = useQuery({ queryKey: ["results", id, runId, status], queryFn: () => api.get<Results>(`/documents/${id}/results`), enabled: Boolean(status) });
    const pages = useQuery({ queryKey: ["pages", id, runId, status], queryFn: () => api.get<Page[]>(`/documents/${id}/pages`), enabled: Boolean(status) });
    const history = useQuery({ queryKey: ["history", id, runId, status], queryFn: () => api.get<History>(`/documents/${id}/history`), enabled: tab === 2 });

    const refreshLists = () => {
        for (const list of ["documents", "search", "review-queue", "overview"]) queryClient.invalidateQueries({ queryKey: [list] });
    };
    const reprocess = useMutation({
        mutationFn: () => api.post(`/documents/${id}/reprocess`),
        onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["document", id] }); refreshLists(); },
    });
    const save = useMutation({ mutationFn: (filename: string) => download(id, filename) });
    const remove = useMutation({
        mutationFn: () => api.post(`/documents/${id}/delete`, { reason: deleteReason }),
        onSuccess: () => { refreshLists(); navigate("/documents"); },
    });

    if (isNotFound(detail.error)) return <DocumentNotFoundPage />;
    if (detail.error) return <ErrorAlert error={detail.error} />;
    const d = detail.data;
    if (!d) return <Loading />;
    const doc = d.document;
    const routing = d.run?.routing;
    const approved = results.data?.approved;
    const approvedThisRun = approved?.provenance["run_id"] === results.data?.run?.id;

    return (
        <>
            <Button component={RouterLink} to="/documents" size="small" startIcon={<ArrowBackIcon />} sx={{ ml: -1, mb: 0.5, color: "text.secondary" }}>All documents</Button>
            <PageTitle
                eyebrow="Document" title={doc.filename} tabTitle="Document"
                subtitle={<>{doc.access_group} · {doc.content_type} · sha256 <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.8125rem" }}>{doc.sha256.slice(0, 12)}…</Box> · uploaded {formatDate(doc.created_at)}</>}
                actions={<>
                    {doc.status === "IN_REVIEW" && can("documents:review") && (
                        <Button variant="contained" component={RouterLink} to={`/review/${id}`}>Open review</Button>
                    )}
                    {can("documents:download") && <Button variant="outlined" onClick={() => save.mutate(doc.filename)} disabled={save.isPending}>Download original</Button>}
                    {can("documents:reprocess") && ["IN_REVIEW", "REJECTED", "FAILED", "APPROVED"].includes(doc.status) && (
                        <Button variant="outlined" onClick={() => reprocess.mutate()} disabled={reprocess.isPending}>Reprocess</Button>
                    )}
                    {can("documents:delete") && <Button color="error" onClick={() => { remove.reset(); setDeleteOpen(true); }}>Delete</Button>}
                </>}
            />
            <ErrorAlert error={lastError(reprocess, save)} />
            <Box sx={{ display: "flex", columnGap: 2, rowGap: 1, alignItems: "center", mt: -1.5, mb: 2.5, flexWrap: "wrap", fontSize: "0.875rem", "& .MuiTypography-root": { fontSize: "0.875rem" }, "& > :not(:first-of-type)": { pl: 2, borderLeft: 1, borderColor: "divider", lineHeight: "20px" } }}>
                <StatusChip status={doc.status} />
                {d.stages.map((s) => (
                    <Box key={s.stage} sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, typography: "caption", color: s.status === "failed" ? "error.main" : "text.secondary" }}>
                        {s.status === "succeeded" && <CheckIcon aria-hidden sx={{ fontSize: 15, color: "success.main" }} />}
                        {`${s.stage}: ${s.status}${s.attempts > 1 ? ` (attempt ${s.attempts}/${s.max_attempts})` : ""}${s.duration_ms ? ` · ${s.duration_ms} ms` : ""}`}
                    </Box>
                ))}
                {d.run && <Typography variant="caption" color="textSecondary">run #{d.run.run_number} ({d.run.trigger}) · pipeline {d.run.pipeline_version}</Typography>}
            </Box>
            {doc.status === "FAILED" && <Alert severity="error" sx={{ mb: 2 }}>{doc.failure_reason ?? d.run?.error}</Alert>}
            {d.prediction && (
                <Paper sx={{ p: 2.5, mb: 3, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 3, alignItems: "start" }}>
                    <Fact label="Predicted type"><Typography variant="h6" component="span">{humanize(d.prediction.label)}</Typography></Fact>
                    <Fact label="Confidence"><Confidence value={d.prediction.confidence} threshold={d.prediction.threshold} /><TypeShown routing={routing} /></Fact>
                    <Fact label="Model">{d.prediction.model_name} {d.prediction.model_version}<Typography variant="caption" color="textSecondary" sx={{ display: "block", overflowWrap: "anywhere" }}>{d.prediction.dataset_version}</Typography></Fact>
                    {doc.document_type && doc.document_type !== d.prediction.label && <Fact label="Reviewer type"><Typography variant="h6" component="span">{humanize(doc.document_type)}</Typography></Fact>}
                    <Fact label="Routing">
                        {routing?.decision?.replace("_", " ") ?? "–"}
                        {routing && routing.document_reasons.length > 0 && <Box sx={{ mt: 0.75 }}><ReasonChips reasons={routing.document_reasons} /></Box>}
                    </Fact>
                </Paper>
            )}

            <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
                <Tab label="Extracted data" /><Tab label="Pages" /><Tab label="History & audit" />
            </Tabs>

            <ErrorAlert error={[results, pages, history][tab].error} />
            {tab === 0 && results.data && (
                <TableContainer component={Paper}>
                    <Table size="small">
                        <TableHead><TableRow><TableCell>Field</TableCell><TableCell>Value</TableCell><TableCell>Confidence</TableCell><TableCell>Page</TableCell><TableCell>Status</TableCell><TableCell>Review reasons</TableCell></TableRow></TableHead>
                        <TableBody>
                            {results.data.fields.map((f) => (
                                <TableRow key={f.id}>
                                    <TableCell>
                                        <Box sx={{ fontWeight: 500 }}>{humanize(f.name)}{f.required && " *"}</Box>
                                        <Box sx={{ fontFamily: MONO, fontSize: "0.75rem", color: "text.secondary" }}>{f.name}</Box>
                                    </TableCell>
                                    <TableCell sx={{ fontWeight: 500, maxWidth: 320 }}>{f.final_value ?? f.value ?? "–"}{f.status === "corrected" && <Typography variant="caption" color="textSecondary" sx={{ display: "block" }}>predicted: {f.value ?? "none"}</Typography>}</TableCell>
                                    <TableCell><Confidence value={f.confidence} threshold={f.threshold} /></TableCell>
                                    <TableCell>{(f.value && f.page_number) || "–"}</TableCell>
                                    <TableCell><Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.875, fontSize: "0.8125rem", color: f.status === "pending" ? "text.secondary" : undefined, "&::before": { content: '""', width: 8, height: 8, borderRadius: "50%", bgcolor: f.status === "pending" ? "#3b5bdb" : f.status === "rejected" ? "#dc2626" : "#16a34a" } }}>{f.status}</Box></TableCell>
                                    <TableCell><ReasonChips reasons={f.review_reasons} /><KnownSupplier field={f} routing={results.data.run?.routing} /></TableCell>
                                </TableRow>
                            ))}
                            {results.data.fields.length === 0 && <TableRow><TableCell colSpan={6}>No extracted fields yet.</TableCell></TableRow>}
                        </TableBody>
                    </Table>
                    {approved && (approvedThisRun ? (
                        <Alert severity="success" sx={{ m: 2 }}>
                            Approved by {approved.approved_by} ({approved.approval_mode}) on {formatDate(approved.created_at)} · schema {approved.schema_version}
                        </Alert>
                    ) : (
                        <Alert severity="warning" sx={{ m: 2 }}>
                            The values above aren't approved. An earlier run was approved by {approved.approved_by} on {formatDate(approved.created_at)}, and other systems receive that result until this document is approved again or rejected.
                        </Alert>
                    ))}
                </TableContainer>
            )}

            {tab === 1 && (
                <Box sx={{ display: "grid", gap: 2 }}>
                    {(pages.data ?? []).map((p) => (
                        <Paper key={p.page_number} sx={{ p: 2, display: "grid", gridTemplateColumns: { md: p.has_image ? "1fr 1fr" : "1fr" }, gap: 2 }}>
                            {p.has_image && <PageViewer documentId={id} page={p.page_number} highlights={[]} />}
                            <Box>
                                <Typography variant="subtitle2">Page {p.page_number} · {p.method === "ocr" ? `OCR (mean word confidence ${((p.ocr_confidence ?? 0) * 100).toFixed(0)}%)` : "embedded text layer"}</Typography>
                                <Box component="pre" sx={{ whiteSpace: "pre-wrap", fontSize: 12, maxHeight: 600, overflow: "auto", bgcolor: "#f8fafc", border: 1, borderColor: "divider", borderRadius: 2, p: 1.5, mt: 1, mb: 0 }}>{p.text}</Box>
                            </Box>
                        </Paper>
                    ))}
                </Box>
            )}

            {tab === 2 && history.data && (
                <Box sx={{ display: "grid", gap: 2 }}>
                    <TableContainer component={Paper}>
                        <Typography variant="subtitle1" sx={{ px: 2.5, pt: 2.25, pb: 1.5 }}>Processing runs</Typography>
                        <Table size="small">
                            <TableHead><TableRow><TableCell>#</TableCell><TableCell>Trigger</TableCell><TableCell>Status</TableCell><TableCell>Stages</TableCell><TableCell>Started</TableCell><TableCell>Finished</TableCell></TableRow></TableHead>
                            <TableBody>
                                {history.data.runs.map((r) => (
                                    <TableRow key={r.id} sx={{ "& td": { verticalAlign: "top" } }}>
                                        <TableCell>{r.run_number}</TableCell><TableCell>{r.trigger}</TableCell><TableCell>{r.status}{r.error && <Typography variant="caption" color="error" sx={{ display: "block" }}>{r.error}</Typography>}</TableCell>
                                        <TableCell><Box sx={{ display: "grid", gridTemplateColumns: "90px 110px minmax(0, 1fr)", columnGap: 1.5, rowGap: 0.75, minWidth: 320, alignItems: "baseline" }}>{(history.data.stages[r.id] ?? []).map((s) => <Fragment key={s.stage}><Box>{s.stage}</Box><Box>{s.status} <Box component="span" sx={{ color: "text.secondary" }}>· {s.attempts}×</Box></Box><Box sx={{ color: "#3d4656", fontFamily: MONO, fontSize: "0.75rem", overflowWrap: "anywhere" }}>{s.engine ?? ""}</Box></Fragment>)}</Box></TableCell>
                                        <TableCell sx={DATE}>{formatDate(r.created_at)}</TableCell><TableCell sx={DATE}>{formatDate(r.finished_at)}</TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </TableContainer>
                    {history.data.decisions.length > 0 && (
                        <TableContainer component={Paper}>
                            <Typography variant="subtitle1" sx={{ px: 2, py: 1.5 }}>Review decisions</Typography>
                            <Table size="small">
                                <TableHead><TableRow><TableCell>When</TableCell><TableCell>Reviewer</TableCell><TableCell>Action</TableCell><TableCell>Target</TableCell><TableCell>Before → after</TableCell><TableCell>Comment</TableCell></TableRow></TableHead>
                                <TableBody>
                                    {history.data.decisions.map((r) => (
                                        <TableRow key={r.id}>
                                            <TableCell sx={DATE}>{formatDate(r.created_at)}</TableCell><TableCell>{r.reviewer_label}</TableCell><TableCell>{r.action}</TableCell><TableCell>{r.target}</TableCell>
                                            <TableCell sx={{ fontFamily: MONO, fontSize: 12, overflowWrap: "anywhere" }}>{JSON.stringify(r.before)} → {JSON.stringify(r.after)}</TableCell><TableCell>{r.comment}</TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </TableContainer>
                    )}
                    <TableContainer component={Paper}>
                        <Typography variant="subtitle1" sx={{ px: 2.5, pt: 2.25, pb: 1.5 }}>Audit trail</Typography>
                        <Table size="small" data-testid="audit-trail" sx={{ "& td": { verticalAlign: "top" } }}>
                            <TableHead><TableRow><TableCell>When</TableCell><TableCell>Actor</TableCell><TableCell>Action</TableCell><TableCell>Outcome</TableCell><TableCell>Details</TableCell></TableRow></TableHead>
                            <TableBody>
                                {history.data.events.map((e) => (
                                    <TableRow key={e.id}>
                                        <TableCell sx={DATE}>{formatDate(e.occurred_at)}</TableCell><TableCell>{e.actor_label}</TableCell><TableCell>{e.action}</TableCell><TableCell>{e.outcome}</TableCell>
                                        <TableCell><Details details={e.details} /></TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    </TableContainer>
                </Box>
            )}

            <Dialog open={deleteOpen} onClose={() => setDeleteOpen(false)}>
                <DialogTitle>Delete document</DialogTitle>
                <DialogContent>
                    <Typography variant="body2" gutterBottom>
                        The original file, derived artefacts, extracted values and approved results are removed. The audit trail is kept, without document content.
                    </Typography>
                    <TextField fullWidth label="Reason (recorded in the audit log)" value={deleteReason} onChange={(e) => setDeleteReason(e.target.value)} sx={{ mt: 1 }} />
                    <ErrorAlert error={remove.error} />
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => setDeleteOpen(false)}>Cancel</Button>
                    <Button color="error" disabled={deleteReason.trim().length < 3 || remove.isPending} onClick={() => remove.mutate()}>Delete</Button>
                </DialogActions>
            </Dialog>
            {!can("documents:review") && doc.status === "IN_REVIEW" && <Typography variant="caption" color="textSecondary">Awaiting review by a reviewer.</Typography>}
        </>
    );
}
