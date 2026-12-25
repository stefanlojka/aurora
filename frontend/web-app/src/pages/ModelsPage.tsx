import { Suspense, lazy, useState } from "react";
import {
    Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Table, TableBody, TableCell,
    TableContainer, TableHead, TableRow, Typography, useMediaQuery,
} from "@mui/material";
import CheckIcon from "@mui/icons-material/Check";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ModelVersion } from "../api/types";
import { ErrorAlert, Loading, NOWRAP, humanize, PageTitle, formatDate, lastError, useWide } from "../components/common";
import { useAuth } from "../auth/AuthContext";
import { MONO } from "../theme";

// The Markdown parser is large and only needed here. Without it, the report is shown as plain text.
const Report = lazy(() => import("../components/Report").catch(() => ({
    default: ({ markdown }: { markdown: string }) => <pre style={{ whiteSpace: "pre-wrap" }}>{markdown}</pre>,
})));

const HEADLINE = [
    ["test_macro_f1", "macro F1"],
    ["test_min_class_recall", "min class recall"],
    ["test_holdout_template_accuracy", "unseen-layout accuracy"],
    ["test_ece", "ECE"],
    ["test_review_rate", "review rate"],
    ["test_extraction_micro_f1", "extraction F1"],
] as const;

const STAGE_COLOR: Record<string, "success" | "default" | "warning" | "info"> = {
    production: "success", candidate: "default", archived: "default", rolled_back: "warning",
};

function ReportDialog({ id, onClose }: { id: string; onClose: () => void }) {
    const detail = useQuery({ queryKey: ["model", id], queryFn: () => api.get<ModelVersion>(`/models/${id}`) });
    const m = detail.data;
    return (
        <Dialog open onClose={onClose} fullWidth slotProps={{ paper: { sx: { maxWidth: 760 } } }}>
            <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
                {m ? `${m.name} ${m.version}` : "Model"}
                {m && <Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} />}
                {m && <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "gates passed" : "gates failed"} />}
            </DialogTitle>
            <DialogContent dividers sx={{ px: 3, py: 2.5 }}>
                <ErrorAlert error={detail.error} />
                {detail.isPending && <Loading />}
                {m && (
                    <>
                        <Box sx={{ display: "grid", gridTemplateColumns: "136px minmax(0, 1fr)", mb: 2.5, typography: "body2", borderTop: 1, borderColor: "divider", "& > *": { py: 0.625, borderBottom: 1, borderColor: "divider" } }}>
                            <Box sx={{ color: "text.secondary" }}>Artifact sha256</Box><Box sx={{ fontFamily: MONO, fontSize: "0.75rem", overflowWrap: "anywhere", alignSelf: "stretch", display: "flex", alignItems: "center" }}>{m.artifact_sha256}</Box>
                            <Box sx={{ color: "text.secondary" }}>Dataset</Box><Box sx={{ fontFamily: MONO, fontSize: "0.75rem", overflowWrap: "anywhere", alignSelf: "stretch", display: "flex", alignItems: "center" }}>{m.dataset_version}</Box>
                            {m.extractor_version && <><Box sx={{ color: "text.secondary" }}>Extraction rules</Box><Box sx={{ fontFamily: MONO, fontSize: "0.75rem", overflowWrap: "anywhere", alignSelf: "stretch", display: "flex", alignItems: "center" }}>{m.extractor_version}{otherRules(m) && ` (in use: ${m.extractor_in_use})`}</Box></>}
                        </Box>
                        <Typography variant="subtitle1">Quality gates</Typography>
                        <Typography variant="body2" color="textSecondary" sx={{ mb: 1.5 }}>Checked against the current quality gates; the package's own verdict was {m.quality_gates.recorded_passed ? "passed" : "failed"}.</Typography>
                        <TableContainer component={Paper} sx={{ mb: 1, boxShadow: "none" }}><Table size="small">
                            <TableHead><TableRow><TableCell>Gate</TableCell><TableCell align="right">Required</TableCell><TableCell align="right">Measured</TableCell><TableCell>Result</TableCell></TableRow></TableHead>
                            <TableBody>
                                {(m.quality_gates.results ?? []).map((g) => (
                                    <TableRow key={g.name}>
                                        <TableCell>{g.name}</TableCell><TableCell align="right" sx={NOWRAP}>{g.op.replace(">=", "≥").replace("<=", "≤")} {g.value}</TableCell><TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>{g.reason ?? (typeof g.actual === "number" ? g.actual.toFixed(3) : g.actual) ?? "–"}</TableCell>
                                        <TableCell>{g.passed ? <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, color: "success.dark", fontSize: "0.8125rem" }}><CheckIcon aria-hidden sx={{ fontSize: 16 }} />passed</Box> : <Chip size="small" label="failed" color="error" />}</TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table></TableContainer>
                        {m.report_markdown && <Typography variant="subtitle1" sx={{ mt: 3 }}>Evaluation report</Typography>}
                        {m.report_markdown ? <Suspense fallback={<CircularProgress size={24} />}><Report markdown={m.report_markdown} /></Suspense> : <Typography>No evaluation report.</Typography>}
                    </>
                )}
            </DialogContent>
            <DialogActions sx={{ px: 3, py: 1.5, boxShadow: "0 -6px 12px -8px rgba(16, 24, 40, 0.16)", position: "relative" }}><Button variant="outlined" onClick={onClose}>Close</Button></DialogActions>
        </Dialog>
    );
}

function metric(m: ModelVersion, key: string) {
    return m.metrics[key] !== undefined ? m.metrics[key].toFixed(3) : "–";
}

/** Shorter headers for a narrow table, where each metric still has its own column. */
const SHORT: Record<string, string> = {
    test_macro_f1: "Macro F1", test_min_class_recall: "Min recall", test_holdout_template_accuracy: "Unseen layouts",
    test_ece: "ECE", test_review_rate: "Review rate", test_extraction_micro_f1: "Extraction F1",
};

/** Extraction is done by rules that come with the worker's release, so a model's own measurements can be of older ones. */
function otherRules(m: ModelVersion) {
    return !!m.extractor_version && !!m.extractor_in_use && m.extractor_version !== m.extractor_in_use;
}

/** The version in use, at a glance, above the list of every version. */
function InProduction({ m }: { m: ModelVersion }) {
    return (
        <Paper sx={{ px: { xs: 2, md: 3 }, py: { xs: 2, md: 2.25 }, mb: 2 }}>
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 2, flexWrap: "wrap" }}>
                <Box sx={{ minWidth: 0 }}>
                    <Typography variant="overline" component="div" sx={{ color: "success.dark" }}>In production</Typography>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, flexWrap: "wrap" }}><Typography component="div" sx={{ fontSize: "1.375rem", fontWeight: 700, lineHeight: 1.3 }}>{m.name} {m.version}</Typography><Chip size="small" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "quality gates passed" : "quality gates failed"} /></Box>
                    <Typography variant="body2" color="textSecondary" sx={{ overflowWrap: "anywhere" }}>
                        trained on <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.8125rem" }}>{m.dataset_version}</Box>
                        {m.promoted_at && <> · promoted {formatDate(m.promoted_at)}{m.promoted_by ? ` by ${m.promoted_by}` : ""}</>}
                    </Typography>
                    {m.extractor_in_use && (
                        <Typography variant="body2" color="textSecondary">
                            Fields are extracted by <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.8125rem" }}>{m.extractor_in_use}</Box>
                            {otherRules(m) && <>; this model's extraction F1 was measured with <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.8125rem" }}>{m.extractor_version}</Box></>}
                        </Typography>
                    )}
                </Box>
            </Box>
        </Paper>
    );
}

export function ModelsPage() {
    const { can } = useAuth();
    // Every detail in a column of its own only from 1680 px: at 1536 px the twelve columns just fitted with this
    // Mac's fonts, and were 92 px too wide with the wider ones on Linux.
    const wide = useMediaQuery("(min-width: 1680px)");
    // From 1200 px the actions have their own last column; below it they end the version line.
    const roomy = useWide("lg");
    const queryClient = useQueryClient();
    const [openId, setOpenId] = useState<string | null>(null);
    const models = useQuery({ queryKey: ["models"], queryFn: () => api.get<ModelVersion[]>("/models") });
    const refresh = () => queryClient.invalidateQueries({ queryKey: ["models"] });
    const promote = useMutation({ mutationFn: (m: ModelVersion) => api.post(`/models/${m.id}/promote`), onSuccess: refresh });
    const rollback = useMutation({ mutationFn: (name: string) => api.post(`/models/rollback/${name}`), onSuccess: refresh });
    const manage = can("models:manage");
    // What the user is about to do, until they confirm it.
    const [asked, setAsked] = useState<{ title: string; text: string; button: string; go: () => void } | null>(null);
    const names = [...new Set((models.data ?? []).map((m) => m.name))];
    const inUse = (name: string) => models.data?.find((m) => m.name === name && m.stage === "production")?.version;
    const askPromote = (m: ModelVersion) => setAsked({
        title: `Promote ${m.name} ${m.version}?`, button: "Promote", go: () => promote.mutate(m),
        text: `Documents processed from now on use it${inUse(m.name) ? ` instead of ${inUse(m.name)}` : ""}. Earlier results and the extraction rules stay as they are.`,
    });
    const askRollback = (name: string) => setAsked({
        title: `Roll back ${name}?`, button: "Roll back", go: () => rollback.mutate(name),
        text: `Documents processed from now on use the version that was in production before${inUse(name) ? ` ${inUse(name)}` : ""}. Earlier results and the extraction rules stay as they are.`,
    });

    const actions = (m: ModelVersion) => (
        <>
            <Button size="small" variant="outlined" onClick={() => setOpenId(m.id)}>Report</Button>
            {manage && m.stage !== "production" && (
                <Button size="small" variant="contained" disabled={!m.quality_gates.passed || promote.isPending} onClick={() => askPromote(m)}>Promote</Button>
            )}
        </>
    );
    const gateTags = (m: ModelVersion) => !m.quality_gates.passed && (m.quality_gates.failed ?? []).map((g) => (
        <Chip key={g} size="small" color="error" title={g} label={humanize(g)} sx={{ maxWidth: wide ? 120 : 140, mt: wide ? 0.5 : 0, display: wide ? "flex" : undefined, width: wide ? "fit-content" : undefined }} />
    ));

    return (
        <>
            <PageTitle
                title="Model registry"
                subtitle="Every version with its training data, measured test metrics and quality-gate result. Only versions that pass their gates can be promoted."
                actions={manage && names.map((name) => (
                    <Button key={name} onClick={() => askRollback(name)} disabled={rollback.isPending}>{names.length > 1 ? `Roll back ${name}` : "Roll back production"}</Button>
                ))}
            />
            <Alert severity="info" sx={{ mb: 2, bgcolor: "background.paper", border: 1, borderColor: "divider", borderLeft: "3px solid", borderLeftColor: "primary.main", color: "text.secondary", fontSize: "0.8125rem", "& .MuiAlert-icon": { color: "primary.main" } }}>
                Metrics are measured on a synthetic, held-out test split (including document layouts not seen in training). They are evidence for this demo, not a claim about real-world documents.
            </Alert>
            <ErrorAlert error={models.error} />
            <ErrorAlert error={lastError(promote, rollback)} />
            {(models.data ?? []).filter((m) => m.stage === "production").map((m) => <InProduction key={m.id} m={m} />)}
            {!!models.data?.length && <Typography variant="subtitle1" component="h2" sx={{ mt: 3, mb: 1 }}>All versions</Typography>}
            <TableContainer component={Paper}>
                <Table size="small" data-testid="models-table" sx={{ "& td, & th": { px: 1 }, "& td:first-of-type, & th:first-of-type": { pl: 2 }, "& td:last-of-type, & th:last-of-type": { pr: wide ? 1 : 2 }, "& td": { verticalAlign: "top", py: 1.5 } }}>
                    <TableHead>
                        {wide ? (
                            <TableRow>
                                <TableCell>Version</TableCell><TableCell>Stage</TableCell><TableCell>Gates</TableCell>
                                {HEADLINE.map(([key, label]) => <TableCell key={key} align="right" title={label}>{SHORT[key]}</TableCell>)}
                                <TableCell>Thresholds</TableCell><TableCell>Created / promoted</TableCell><TableCell />
                            </TableRow>
                        ) : (
                            <TableRow>
                                <TableCell sx={{ verticalAlign: "bottom" }}>Version</TableCell>
                                {HEADLINE.map(([key, label]) => <TableCell key={key} align="right" title={label} sx={{ verticalAlign: "bottom", lineHeight: 1.3, width: 84 }}>{SHORT[key]}</TableCell>)}
                                {roomy && <TableCell sx={{ width: "1%" }} />}
                            </TableRow>
                        )}
                    </TableHead>
                    <TableBody>
                        {(models.data ?? []).map((m) => (
                            <TableRow key={m.id} hover>
                                {wide ? (
                                    <TableCell sx={{ minWidth: 115 }}>
                                        <Box component="span" sx={{ fontWeight: 700, fontSize: "1.0625rem" }}>{m.version}</Box>
                                        <Typography variant="caption" sx={{ display: "block", overflowWrap: "anywhere" }} color="textSecondary">{m.dataset_version}</Typography>
                                    </TableCell>
                                ) : (
                                    // Below 1680 px the details stand under the version, so that each metric keeps its own column.
                                    <TableCell sx={{ minWidth: 115 }}>
                                        <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.75 }}>
                                            <Box component="span" sx={{ fontWeight: 700, fontSize: "1.0625rem", mr: 0.5 }}>{m.version}</Box>
                                            <Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} />
                                            <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "gates passed" : "gates failed"} />
                                            {!roomy && <Box sx={{ display: "flex", gap: 0.75, ml: "auto" }}>{actions(m)}</Box>}
                                        </Box>
                                        {!m.quality_gates.passed && <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, mt: 0.75 }}>{gateTags(m)}</Box>}
                                        <Box sx={{ display: "flex", flexWrap: "wrap", columnGap: 2, rowGap: 0.25, mt: 0.75, fontSize: "0.75rem", lineHeight: 1.5, color: "text.secondary", "& b": { fontWeight: 500, color: "#8a90a0", mr: 0.5 } }}>
                                            <Box component="span" sx={{ overflowWrap: "anywhere" }}><b>Dataset</b><Box component="span" sx={{ fontFamily: MONO }}>{m.dataset_version}</Box></Box>
                                            <Box component="span"><b>Created</b>{formatDate(m.created_at)}</Box>
                                            {m.promoted_at && <Box component="span"><b>Promoted</b>{formatDate(m.promoted_at)} by {m.promoted_by}</Box>}
                                            <Box component="span"><b>Thresholds</b>type ≥ {m.thresholds.classification ?? "–"}, field ≥ {m.thresholds.field ?? "–"}</Box>
                                        </Box>
                                    </TableCell>
                                )}
                                {wide && <TableCell><Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} /></TableCell>}
                                {wide && (
                                    <TableCell sx={{ minWidth: 120 }}>
                                        <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "passed" : "failed"} />
                                        {gateTags(m)}
                                    </TableCell>
                                )}
                                {HEADLINE.map(([key]) => (
                                    <TableCell key={key} align="right" sx={{ fontVariantNumeric: "tabular-nums", fontWeight: wide ? undefined : 600, color: m.quality_gates.failed?.includes(key) ? "error.main" : undefined }}>{metric(m, key)}</TableCell>
                                ))}
                                {!wide && roomy && <TableCell sx={{ width: "1%", pl: "16px !important" }}><Box sx={{ display: "flex", gap: 0.75, justifyContent: "flex-end" }}>{actions(m)}</Box></TableCell>}
                                {wide && <TableCell sx={{ whiteSpace: "nowrap" }}>type ≥ {m.thresholds.classification ?? "–"}<br />field ≥ {m.thresholds.field ?? "–"}</TableCell>}
                                {wide && <TableCell>{formatDate(m.created_at)}{m.promoted_at && <Typography variant="caption" sx={{ display: "block" }}>promoted {formatDate(m.promoted_at)} by {m.promoted_by}</Typography>}</TableCell>}
                                {wide && (
                                    <TableCell sx={{ width: "1%" }}>
                                        <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>{actions(m)}</Box>
                                    </TableCell>
                                )}
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </TableContainer>
            {asked && (
                <Dialog open onClose={() => setAsked(null)}>
                    <DialogTitle>{asked.title}</DialogTitle>
                    <DialogContent><Typography variant="body2">{asked.text}</Typography></DialogContent>
                    <DialogActions>
                        <Button onClick={() => setAsked(null)}>Cancel</Button>
                        <Button variant="contained" onClick={() => { asked.go(); setAsked(null); }}>{asked.button}</Button>
                    </DialogActions>
                </Dialog>
            )}
            {openId && <ReportDialog id={openId} onClose={() => setOpenId(null)} />}
        </>
    );
}
