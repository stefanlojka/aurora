import { Fragment, Suspense, lazy, useState } from "react";
import {
    Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Table, TableBody, TableCell,
    TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ModelVersion } from "../api/types";
import { ErrorAlert, Loading, PageTitle, formatDate, lastError, useWide } from "../components/common";
import { useAuth } from "../auth/AuthContext";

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
        <Dialog open onClose={onClose} maxWidth="lg" fullWidth>
            <DialogTitle>{m ? `${m.name} ${m.version}` : "Model"}</DialogTitle>
            <DialogContent dividers sx={{ "& table": { borderCollapse: "collapse", my: 1, fontSize: 13 }, "& td, & th": { border: 1, borderColor: "divider", px: 1, py: 0.25 } }}>
                <ErrorAlert error={detail.error} />
                {detail.isPending && <Loading />}
                {m && (
                    <>
                        <Typography variant="body2" sx={{ mb: 1 }}>artifact sha256 <code>{m.artifact_sha256}</code> · dataset {m.dataset_version}</Typography>
                        <Typography variant="subtitle1">Quality gates</Typography>
                        <Typography variant="body2" color="text.secondary">Checked against the current quality gates; the package's own verdict was {m.quality_gates.recorded_passed ? "passed" : "failed"}.</Typography>
                        <Table size="small" sx={{ mb: 2 }}>
                            <TableHead><TableRow><TableCell>Gate</TableCell><TableCell>Required</TableCell><TableCell>Measured</TableCell><TableCell>Result</TableCell></TableRow></TableHead>
                            <TableBody>
                                {(m.quality_gates.results ?? []).map((g) => (
                                    <TableRow key={g.name}>
                                        <TableCell>{g.name}</TableCell><TableCell>{g.op} {g.value}</TableCell><TableCell>{g.reason ?? g.actual ?? "–"}</TableCell>
                                        <TableCell><Chip size="small" label={g.passed ? "passed" : "failed"} color={g.passed ? "success" : "error"} /></TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                        {m.report_markdown ? <Suspense fallback={<CircularProgress size={24} />}><Report markdown={m.report_markdown} /></Suspense> : <Typography>No evaluation report.</Typography>}
                    </>
                )}
            </DialogContent>
            <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
        </Dialog>
    );
}

/** When a version was created and promoted, in one line for a narrow window. */
function created(m: ModelVersion) {
    return `created ${formatDate(m.created_at)}${m.promoted_at ? ` · promoted ${formatDate(m.promoted_at)} by ${m.promoted_by}` : ""}`;
}

/** A gate's name, which may wrap after each underscore. */
function breakable(name: string) {
    return name.split(/(?<=_)/).map((part, i) => <Fragment key={i}>{i > 0 && <wbr />}{part}</Fragment>);
}

function metric(m: ModelVersion, key: string) {
    return m.metrics[key] !== undefined ? m.metrics[key].toFixed(3) : "–";
}

/** Below 1536 px (a tablet, most laptops): the metrics in one column, the stage and dates under the version. */
function Metrics({ m }: { m: ModelVersion }) {
    return (
        <Box sx={{ display: "grid", gridTemplateColumns: "auto auto", columnGap: 1, typography: "caption", lineHeight: 1.5 }}>
            {HEADLINE.map(([key, label]) => (
                <Fragment key={key}><Box component="span" sx={{ color: "text.secondary" }}>{label}</Box><Box component="span" sx={{ textAlign: "right" }}>{metric(m, key)}</Box></Fragment>
            ))}
        </Box>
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
            <TableContainer component={Paper}>
                <Table size="small" data-testid="models-table" sx={{ "& td, & th": { px: 1 } }}>
                    <TableHead>
                        {wide ? (
                            <TableRow>
                                <TableCell>Version</TableCell><TableCell>Stage</TableCell><TableCell>Gates</TableCell>
                                {HEADLINE.map(([, label]) => <TableCell key={label} align="right">{label}</TableCell>)}
                                <TableCell>Thresholds</TableCell><TableCell>Created / promoted</TableCell><TableCell />
                            </TableRow>
                        ) : (
                            <TableRow>
                                <TableCell>Version</TableCell><TableCell>Gates</TableCell><TableCell>Test metrics</TableCell>
                                <TableCell>Thresholds</TableCell><TableCell />
                            </TableRow>
                        )}
                    </TableHead>
                    <TableBody>
                        {(models.data ?? []).map((m) => (
                            <TableRow key={m.id} hover>
                                <TableCell sx={{ minWidth: 115 }}>
                                    <b>{m.version}</b>
                                    {!wide && <Chip size="small" sx={{ ml: 1 }} label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} />}
                                    <Typography variant="caption" sx={{ display: "block", overflowWrap: "anywhere" }} color="text.secondary">{m.dataset_version}</Typography>
                                    {!wide && <Typography variant="caption" sx={{ display: "block" }} color="text.secondary">{created(m)}</Typography>}
                                </TableCell>
                                {wide && <TableCell><Chip size="small" label={m.stage.replace("_", " ")} color={STAGE_COLOR[m.stage] ?? "default"} /></TableCell>}
                                <TableCell sx={{ minWidth: 150 }}>
                                    <Chip size="small" variant="outlined" color={m.quality_gates.passed ? "success" : "error"} label={m.quality_gates.passed ? "passed" : "failed"} />
                                    {!m.quality_gates.passed && (m.quality_gates.failed ?? []).map((g) => (
                                        <Typography key={g} variant="caption" color="error" sx={{ display: "block", lineHeight: 1.4, mt: 0.5 }}>{breakable(g)}</Typography>
                                    ))}
                                </TableCell>
                                {wide
                                    ? HEADLINE.map(([key]) => <TableCell key={key} align="right">{metric(m, key)}</TableCell>)
                                    : <TableCell><Metrics m={m} /></TableCell>}
                                <TableCell>type ≥ {m.thresholds.classification ?? "–"}<br />field ≥ {m.thresholds.field ?? "–"}</TableCell>
                                {wide && <TableCell>{formatDate(m.created_at)}{m.promoted_at && <Typography variant="caption" sx={{ display: "block" }}>promoted {formatDate(m.promoted_at)} by {m.promoted_by}</Typography>}</TableCell>}
                                <TableCell>
                                    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
                                        <Button size="small" onClick={() => setOpenId(m.id)}>Report</Button>
                                        {manage && m.stage !== "production" && (
                                            <Button size="small" variant="outlined" disabled={!m.quality_gates.passed || promote.isPending} onClick={() => askPromote(m)}>Promote</Button>
                                        )}
                                    </Box>
                                </TableCell>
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
