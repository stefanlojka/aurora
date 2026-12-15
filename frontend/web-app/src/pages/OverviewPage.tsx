import { Box, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DocumentStatus, ModelVersion, Overview } from "../api/types";
import { ErrorAlert, Loading, PageTitle, StatusChip } from "../components/common";
import { useAuth } from "../auth/AuthContext";

/** Less space between the columns on a phone. */
const NARROW = { "& td, & th": { px: { xs: 0.5, md: 2 } } };

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
    return (
        <Paper sx={{ p: 2 }}>
            <Typography variant="overline" color="text.secondary">{label}</Typography>
            <Typography variant="h4">{value}</Typography>
            {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}
        </Paper>
    );
}

export function OverviewPage() {
    const { can } = useAuth();
    const overview = useQuery({ queryKey: ["overview"], queryFn: () => api.get<Overview>("/overview"), refetchInterval: 10_000 });
    const models = useQuery({ queryKey: ["models"], queryFn: () => api.get<ModelVersion[]>("/models"), enabled: can("models:read") });
    const o = overview.data;
    const production = models.data?.find((m) => m.stage === "production");
    const totalRouted = o ? Object.values(o.routing).reduce((a, b) => a + b, 0) : 0;
    const reviewShare = o && totalRouted ? (o.routing["review_required"] ?? 0) / totalRouted : null;
    const inReview = o?.documents_by_status["IN_REVIEW"] ?? 0;

    return (
        <>
            <PageTitle title="Overview" subtitle="Documents you have access to. Refreshes every 10 seconds." />
            <ErrorAlert error={overview.error} />
            {overview.isPending && <Loading />}
            {o && (
                <>
                    <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 2, mb: 3 }}>
                        <Stat label="Uploaded (24h)" value={o.uploaded_last_24h} />
                        <Stat label="Awaiting review" value={inReview} />
                        <Stat label="Routed to review" value={reviewShare === null ? "–" : `${(reviewShare * 100).toFixed(0)}%`} hint={`${totalRouted} processed runs`} />
                        <Stat label="Oldest in processing" value={o.oldest_pending_age_s === null ? "–" : `${Math.round(o.oldest_pending_age_s)} s`} />
                        <Stat label="Production model" value={production?.version ?? "–"} hint={production?.dataset_version} />
                    </Box>
                    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "repeat(2, minmax(0, 1fr))" }, gap: 2 }}>
                        <Paper sx={{ p: 2 }}>
                            <Typography variant="subtitle1" gutterBottom>Documents by status</Typography>
                            <Table size="small">
                                <TableBody>
                                    {Object.entries(o.documents_by_status).map(([status, count]) => (
                                        <TableRow key={status}>
                                            <TableCell><StatusChip status={status as DocumentStatus} /></TableCell>
                                            <TableCell align="right">{count}</TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </Paper>
                        <Paper sx={{ p: 2 }}>
                            <Typography variant="subtitle1" gutterBottom>Processing stages</Typography>
                            <TableContainer>
                                <Table size="small" sx={NARROW}>
                                    <TableHead>
                                        <TableRow><TableCell>Stage</TableCell><TableCell>Status</TableCell><TableCell align="right">Count</TableCell><TableCell align="right">Avg duration</TableCell><TableCell align="right">Attempts</TableCell></TableRow>
                                    </TableHead>
                                    <TableBody>
                                        {o.stages.map((s) => (
                                            <TableRow key={`${s.stage}-${s.status}`}>
                                                <TableCell>{s.stage}</TableCell><TableCell>{s.status}</TableCell><TableCell align="right">{s.count}</TableCell>
                                                <TableCell align="right">{s.avg_duration_ms === null ? "–" : `${Math.round(s.avg_duration_ms)} ms`}</TableCell>
                                                <TableCell align="right">{s.attempts}</TableCell>
                                            </TableRow>
                                        ))}
                                    </TableBody>
                                </Table>
                            </TableContainer>
                        </Paper>
                        <Paper sx={{ p: 2 }}>
                            <Typography variant="subtitle1" gutterBottom>Predictions by model version</Typography>
                            <TableContainer>
                                <Table size="small" sx={NARROW}>
                                    <TableHead><TableRow><TableCell>Version</TableCell><TableCell align="right">Predictions</TableCell><TableCell align="right">Mean confidence</TableCell><TableCell align="right">Mean latency</TableCell></TableRow></TableHead>
                                    <TableBody>
                                        {o.predictions_by_model.map((p) => (
                                            <TableRow key={`${p.model_name}-${p.model_version}`}>
                                                <TableCell>{p.model_name} {p.model_version}</TableCell><TableCell align="right">{p.count}</TableCell>
                                                <TableCell align="right">{(p.avg_confidence * 100).toFixed(1)}%</TableCell>
                                                <TableCell align="right">{p.avg_latency_ms === null ? "–" : `${p.avg_latency_ms.toFixed(1)} ms`}</TableCell>
                                            </TableRow>
                                        ))}
                                    </TableBody>
                                </Table>
                            </TableContainer>
                        </Paper>
                        <Paper sx={{ p: 2 }}>
                            <Typography variant="subtitle1" gutterBottom>Field review outcomes</Typography>
                            <Table size="small">
                                <TableBody>
                                    {Object.entries(o.field_review_status).map(([status, count]) => (
                                        <TableRow key={status}><TableCell>{status}</TableCell><TableCell align="right">{count}</TableCell></TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                            <Typography variant="caption" color="text.secondary">Corrections are captured as labelled feedback for retraining.</Typography>
                        </Paper>
                    </Box>
                </>
            )}
        </>
    );
}
