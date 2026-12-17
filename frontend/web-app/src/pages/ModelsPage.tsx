import { Suspense, lazy, useState } from "react";
import {
    Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Table, TableBody, TableCell,
    TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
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
    production: "success", candidate: "info", archived: "default", rolled_back: "warning",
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
                        <Box sx={{ display: "grid", gridTemplateColumns: "max-content minmax(0, 1fr)", columnGap: 2, rowGap: 0.5, mb: 2.5, typography: "body2" }}>
                            <Box sx={{ color: "text.secondary" }}>artifact sha256</Box><Box sx={{ fontFamily: MONO, fontSize: "0.8125rem", overflowWrap: "anywhere" }}>{m.artifact_sha256}</Box>
                            <Box sx={{ color: "text.secondary" }}>dataset</Box><Box sx={{ fontFamily: MONO, fontSize: "0.8125rem", overflowWrap: "anywhere" }}>{m.dataset_version}</Box>
                        </Box>
                        <Typography variant="subtitle1">Quality gates</Typography>
                        <Typography variant="body2" color="textSecondary" sx={{ mb: 1.5 }}>Checked against the current quality gates; the package's own verdict was {m.quality_gates.recorded_passed ? "passed" : "failed"}.</Typography>
                        <TableContainer component={Paper} sx={{ mb: 1, boxShadow: "none" }}><Table size="small">
                            <TableHead><TableRow><TableCell>Gate</TableCell><TableCell align="right">Required</TableCell><TableCell align="right">Measured</TableCell><TableCell>Result</TableCell></TableRow></TableHead>
                            <TableBody>
                                {(m.quality_gates.results ?? []).map((g) => (
                                    <TableRow key={g.name}>
                                        <TableCell>{g.name}</TableCell><TableCell align="right" sx={NOWRAP}>{g.op} {g.value}</TableCell><TableCell align="right">{g.reason ?? g.actual ?? "–"}</TableCell>
                                        <TableCell><Chip size="small" label={g.passed ? "passed" : "failed"} color={g.passed ? "success" : "error"} /></TableCell>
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

/** When a version was created and promoted, in one line for a narrow window. */
function created(m: ModelVersion) {
    return `created ${formatDate(m.created_at)}${m.promoted_at ? ` · promoted ${formatDate(m.promoted_at)} by ${m.promoted_by}` : ""}`;
}

/** The training data, dates and thresholds, in one line under the version. */
function details(m: ModelVersion) {
    return `${m.dataset_version} · ${created(m)} · thresholds: type ≥ ${m.thresholds.classification ?? "–"}, field ≥ ${m.thresholds.field ?? "–"}`;
}

function metric(m: ModelVersion, key: string) {
    return m.metrics[key] !== undefined ? m.metrics[key].toFixed(3) : "–";
}

/** Shorter headers for a narrow table, where each metric still has its own column. */
const SHORT: Record<string, string> = {
    test_macro_f1: "macro F1", test_min_class_recall: "min recall", test_holdout_template_accuracy: "unseen layouts",
    test_ece: "ECE", test_review_rate: "review rate", test_extraction_micro_f1: "extraction F1",
};

/** The version in use, at a glance, above the list of every version. */
function InProduction({ m }: { m: ModelVersion }) {
    return (
        <Paper sx={{ p: { xs: 2, md: 3 }, mb: 2 }}>
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 2, flexWrap: "wrap", mb: 2.5 }}>
                <Box sx={{ minWidth: 0 }}>
                    <Typography variant="overline" component="div" sx={{ color: "success.dark" }}>In production</Typography>
                    <Typography component="div" sx={{ fontSize: "1.375rem", fontWeight: 700, lineHeight: 1.3 }}>{m.name} {m.version}</Typography>
                    <Typography variant="body2" color="textSecondary" sx={{ overflowWrap: "anywhere" }}>
                        trained on <Box component="span" sx={{ fontFamily: MONO, fontSize: "0.8125rem" }}>{m.dataset_version}</Box>
                        {m.promoted_at && <> · promoted {formatDate(m.promoted_at)}{m.promoted_by ? ` by ${m.promoted_by}` : ""}</>}
                    </Typography>
                </Box>
                <Chip size="small" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "quality gates passed" : "quality gates failed"} />
            </Box>
            <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 1.5, fontVariantNumeric: "tabular-nums" }}>
                {HEADLINE.map(([key, label]) => (
                    <Box key={key} sx={{ px: 1.75, py: 1, borderRadius: 2, bgcolor: "#f5f7fb", border: "1px solid #e6e9f0", minWidth: 0 }}>
                        <Typography variant="caption" color="textSecondary" component="div" noWrap title={label} sx={{ lineHeight: 1.4, fontSize: "0.75rem" }}>{label}</Typography>
                        <Typography component="div" sx={{ fontSize: "1.25rem", fontWeight: 700, lineHeight: 1.35, color: m.quality_gates.failed?.includes(key) ? "error.main" : undefined }}>{metric(m, key)}</Typography>
                    </Box>
                ))}
            </Box>
        </Paper>
    );
}

export function ModelsPage() {
    const { can } = useAuth();
    const wide = useWide("xl");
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
        text: `Documents processed from now on use it${inUse(m.name) ? ` instead of ${inUse(m.name)}` : ""}. Earlier results stay as they are.`,
    });
    const askRollback = (name: string) => setAsked({
        title: `Roll back ${name}?`, button: "Roll back", go: () => rollback.mutate(name),
        text: `Documents processed from now on use the version that was in production before${inUse(name) ? ` ${inUse(name)}` : ""}. Earlier results stay as they are.`,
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
        <Box key={g} sx={{ width: "fit-content", maxWidth: 120, mt: wide ? 0.5 : 0, px: 0.75, py: 0.125, borderRadius: "6px", fontSize: "0.75rem", lineHeight: 1.5, color: "error.dark", bgcolor: "#fdecec", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={g}>{humanize(g)}</Box>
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
            <Alert severity="info" sx={{ mb: 2 }}>
                Metrics are measured on a synthetic, held-out test split (including document layouts not seen in training). They are evidence for this demo, not a claim about real-world documents.
            </Alert>
            <ErrorAlert error={models.error} />
            <ErrorAlert error={lastError(promote, rollback)} />
            {(models.data ?? []).filter((m) => m.stage === "production").map((m) => <InProduction key={m.id} m={m} />)}
            {!!models.data?.length && <Typography variant="subtitle1" component="h2" sx={{ mt: 3, mb: 1 }}>All versions</Typography>}
            <TableContainer component={Paper}>
                <Table size="small" data-testid="models-table" sx={{ "& td, & th": { px: 1 }, "& td:first-of-type, & th:first-of-type": { pl: 2 }, "& td:last-of-type, & th:last-of-type": { pr: wide ? undefined : 2 }, "& td": { verticalAlign: wide ? "top" : "middle", py: 1.5 } }}>
                    <TableHead>
                        {wide ? (
                            <TableRow>
                                <TableCell>Version</TableCell><TableCell>Stage</TableCell><TableCell>Gates</TableCell>
                                {HEADLINE.map(([, label]) => <TableCell key={label} align="right">{label}</TableCell>)}
                                <TableCell>Thresholds</TableCell><TableCell>Created / promoted</TableCell><TableCell />
                            </TableRow>
                        ) : (
                            <TableRow>
                                <TableCell sx={{ verticalAlign: "bottom" }}>Version</TableCell>
                                {HEADLINE.map(([key, label]) => <TableCell key={key} align="right" title={label} sx={{ verticalAlign: "bottom", lineHeight: 1.3, width: 84 }}>{SHORT[key]}</TableCell>)}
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
                                    // Below 1536 px the details stand under the version, so that each metric keeps its own column.
                                    <TableCell sx={{ minWidth: 115 }}>
                                        <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.75 }}>
                                            <Box component="span" sx={{ fontWeight: 700, fontSize: "1.0625rem", mr: 0.5 }}>{m.version}</Box>
                                            <Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} />
                                            <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "gates passed" : "gates failed"} />
                                            {gateTags(m)}
                                            <Box sx={{ display: "flex", gap: 0.75, ml: "auto" }}>{actions(m)}</Box>
                                        </Box>
                                        <Typography variant="caption" sx={{ display: "block", mt: 0.5, overflowWrap: "anywhere" }} color="textSecondary">
                                            {details(m)}
                                        </Typography>
                                    </TableCell>
                                )}
                                {wide && <TableCell><Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} /></TableCell>}
                                {wide && (
                                    <TableCell sx={{ minWidth: 140 }}>
                                        <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "passed" : "failed"} />
                                        {gateTags(m)}
                                    </TableCell>
                                )}
                                {HEADLINE.map(([key]) => (
                                    <TableCell key={key} align="right" sx={{ fontVariantNumeric: "tabular-nums", fontWeight: wide ? undefined : 600, color: m.quality_gates.failed?.includes(key) ? "error.main" : undefined }}>{metric(m, key)}</TableCell>
                                ))}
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
