import type { ReactNode } from "react";
import { Box, Paper, Tooltip, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DocumentStatus, ModelVersion, Overview } from "../api/types";
import { ErrorAlert, Loading, PageTitle } from "../components/common";
import { MONO } from "../theme";
import UploadFileIcon from "@mui/icons-material/UploadFile";
import RateReviewIcon from "@mui/icons-material/RateReview";
import CallSplitIcon from "@mui/icons-material/CallSplit";
import HourglassEmptyIcon from "@mui/icons-material/HourglassEmpty";
import ScienceIcon from "@mui/icons-material/Science";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import { useAuth } from "../auth/AuthContext";

/** Less space between the columns on a phone. */
const NARROW = { "& td, & th": { px: { xs: 0.5, md: 1.5 } } };

const STATUS_TONE: Record<DocumentStatus, string> = {
    RECEIVED: "#98a2b3", QUEUED: "#98a2b3", OCR_RUNNING: "#38bdf8", OCR_COMPLETED: "#38bdf8", INFERENCE_RUNNING: "#38bdf8",
    IN_REVIEW: "#5b72d6", APPROVED: "#22c55e", REJECTED: "#667085", FAILED: "#ef4444",
};
/** Always listed, also at zero, so that a breakdown reads as one even when everything is in one state. */
const MAIN_STATUSES: DocumentStatus[] = ["IN_REVIEW", "APPROVED", "REJECTED", "FAILED"];
const MAIN_OUTCOMES = ["pending", "confirmed", "corrected", "rejected"];
function withZeros<K extends string>(counts: Partial<Record<K, number>>, main: K[]) {
    return [...main, ...(Object.keys(counts) as K[]).filter((k) => !main.includes(k))].map((k) => [k, counts[k] ?? 0] as const);
}
const FIELD_TONE: Record<string, string> = { pending: "#3b5bdb", confirmed: "#16a34a", corrected: "#d97706", rejected: "#9b6b6b" };

/** How a total divides: one bar, then each part with its count and share. */
function Breakdown({ parts }: { parts: { key: string; count: number; color: string; label: ReactNode }[] }) {
    const total = parts.reduce((sum, p) => sum + p.count, 0);
    if (!total) return <Typography variant="body2" color="textSecondary">Nothing yet.</Typography>;
    return (
        <>
            <Table size="small" sx={{ "& td": { py: 0.875 } }}>
                <TableBody>
                    {parts.map((p) => (
                        <TableRow key={p.key}>
                            <TableCell sx={{ pl: 0, width: 128, whiteSpace: "nowrap" }}><Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: p.color, flexShrink: 0, opacity: p.count ? 1 : 0.55 }} /><Box sx={{ color: p.count ? "text.primary" : "text.secondary" }}>{p.label}</Box></Box></TableCell>
                            <TableCell sx={{ px: 1.5 }}>
                                {p.count > 0 && (
                                    <Box aria-hidden sx={{ height: 6, borderRadius: 3, bgcolor: "#e2e5ee", overflow: "hidden" }}>
                                        <Box sx={{ height: 1, width: `${(100 * p.count) / total}%`, bgcolor: p.color, borderRadius: 3 }} />
                                    </Box>
                                )}
                            </TableCell>
                            <TableCell align="right" sx={{ width: 40, fontWeight: 600, color: p.count ? "text.primary" : "#6b7280" }}>{p.count}</TableCell>
                            <TableCell align="right" sx={{ color: "#6b7280", width: 52, pr: 0 }}>{Math.round((100 * p.count) / total)}%</TableCell>
                        </TableRow>
                    ))}
                    <TableRow sx={{ "& td": { borderBottom: 0, pt: 1.25, fontWeight: 600 } }}>
                        <TableCell sx={{ pl: 0 }}>Total</TableCell><TableCell /><TableCell align="right">{total}</TableCell><TableCell sx={{ pr: 0 }} />
                    </TableRow>
                </TableBody>
            </Table>
        </>
    );
}

function Stat({ label, value, hint, icon, mono = false }: { label: string; value: string | number; hint: string; icon: ReactNode; mono?: boolean }) {
    return (
        <Paper sx={{ px: 2.5, py: 2, display: "flex", flexDirection: "column", gap: 0.75, minWidth: 0 }}>
            <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 1 }}>
                <Typography variant="overline" component="div" noWrap title={label} sx={{ letterSpacing: "0.04em" }}>{label}</Typography>
                <Box aria-hidden sx={{ display: "grid", placeItems: "center", width: 20, height: 20, flexShrink: 0, color: "#98a2b3", "& svg": { fontSize: 18 } }}>{icon}</Box>
            </Box>
            <Typography variant="h4" component="div" color={value === "–" ? "textDisabled" : "textPrimary"} sx={{ fontVariantNumeric: "tabular-nums" }}>{value}</Typography>
            <Typography variant="caption" color="textSecondary" noWrap title={hint} sx={mono ? { fontFamily: MONO, fontSize: "0.75rem" } : undefined}>{hint}</Typography>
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
                    <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 2, mb: 2 }}>
                        <Stat label="Uploaded (24h)" value={o.uploaded_last_24h} hint="documents in the last day" icon={<UploadFileIcon />} />
                        <Stat label="Awaiting review" value={inReview} hint="documents in the queue" icon={<RateReviewIcon />} />
                        <Stat label="Routed to review" value={reviewShare === null ? "–" : `${(reviewShare * 100).toFixed(0)}%`} hint={`of ${totalRouted} processed runs`} icon={<CallSplitIcon />} />
                        <Stat label="Oldest pending" value={o.oldest_pending_age_s === null ? "–" : `${Math.round(o.oldest_pending_age_s)} s`} hint={o.oldest_pending_age_s === null ? "nothing in processing" : "since upload"} icon={<HourglassEmptyIcon />} />
                        <Stat label="Production model" value={production?.version ?? "–"} hint={production?.dataset_version ?? "none promoted"} icon={<ScienceIcon />} />
                    </Box>
                    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", lg: "repeat(2, minmax(0, 1fr))" }, gap: 2, alignItems: "start" }}>
                        <Paper sx={{ p: 2.5 }}>
                            <Typography variant="subtitle1" sx={{ mb: 1.5 }}>Documents by status</Typography>
                            <Breakdown parts={withZeros(o.documents_by_status as Partial<Record<DocumentStatus, number>>, MAIN_STATUSES).map(([status, count]) => ({
                                key: status, count, color: STATUS_TONE[status as DocumentStatus], label: <Typography variant="body2">{status.replace("_", " ").toLowerCase()}</Typography>,
                            }))} />
                        </Paper>
                        <Paper sx={{ p: 2.5 }}>
                            <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, mb: 1.5 }}>
                                <Typography variant="subtitle1">Field review outcomes</Typography>
                                <Tooltip title="Corrections are captured as labelled feedback for retraining.">
                                    <InfoOutlinedIcon tabIndex={0} aria-label="Corrections are captured as labelled feedback for retraining." sx={{ fontSize: 16, color: "text.secondary" }} />
                                </Tooltip>
                            </Box>
                            <Breakdown parts={withZeros(o.field_review_status, MAIN_OUTCOMES).map(([status, count]) => ({
                                key: status, count, color: FIELD_TONE[status] ?? "#98a2b3", label: <Typography variant="body2">{status}</Typography>,
                            }))} />
                        </Paper>
                        <Paper sx={{ p: 2.5 }}>
                            <Typography variant="subtitle1" sx={{ mb: 1 }}>Processing stages</Typography>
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
                        <Paper sx={{ p: 2.5 }}>
                            <Typography variant="subtitle1" sx={{ mb: 1 }}>Predictions by model version</Typography>
                            <TableContainer>
                                <Table size="small" sx={NARROW}>
                                    <TableHead><TableRow><TableCell>Version</TableCell><TableCell align="right">Predictions</TableCell><TableCell align="right">Mean confidence</TableCell><TableCell align="right">Mean latency</TableCell></TableRow></TableHead>
                                    <TableBody>
                                        {o.predictions_by_model.map((p) => (
                                            <TableRow key={`${p.model_name}-${p.model_version}`}>
                                                <TableCell sx={{ whiteSpace: "nowrap" }}>{p.model_name} {p.model_version}</TableCell><TableCell align="right">{p.count}</TableCell>
                                                <TableCell align="right">{(p.avg_confidence * 100).toFixed(1)}%</TableCell>
                                                <TableCell align="right">{p.avg_latency_ms === null ? "–" : `${p.avg_latency_ms.toFixed(1)} ms`}</TableCell>
                                            </TableRow>
                                        ))}
                                    </TableBody>
                                </Table>
                            </TableContainer>
                        </Paper>
                    </Box>
                </>
            )}
        </>
    );
}
