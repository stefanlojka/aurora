import { Box, Chip, Tooltip, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow } from "@mui/material";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ReviewQueue } from "../api/types";
import CheckIcon from "@mui/icons-material/Check";
import { humanize, Confidence, DocumentCell, ErrorAlert, NOWRAP, PageTitle, ReasonChips, formatDate, useWide } from "../components/common";

export function ReviewQueuePage() {
    const wide = useWide();
    const [page, setPage] = useState(0);
    const [pageSize, setPageSize] = useState(25);
    const queue = useQuery({
        queryKey: ["review-queue", page, pageSize],
        queryFn: () => api.get<ReviewQueue>(`/review/queue?limit=${pageSize}&offset=${page * pageSize}`),
        refetchInterval: 10_000,
        placeholderData: keepPreviousData,
    });
    const total = queue.data?.total ?? 0;
    // Resolving items shrinks the queue: never stay on a page that no longer exists.
    useEffect(() => {
        const last = Math.max(0, Math.ceil(total / pageSize) - 1);
        if (page > last) setPage(last);
    }, [total, page, pageSize]);
    return (
        <>
            <PageTitle title="Review queue" subtitle={queue.data ? `${total} awaiting a human decision. Flagged documents are listed first, then the oldest.` : undefined} />
            <ErrorAlert error={queue.error} />
            <TableContainer component={Paper}>
                <Table size="small" data-testid="review-queue" sx={{ "& td, & th": { px: { xs: 1, lg: 2 } } }}>
                    <TableHead>
                        <TableRow>
                            {wide ? <>
                                <TableCell>Document</TableCell><TableCell>Predicted type</TableCell><TableCell>Confidence</TableCell>
                                <TableCell>Why review?</TableCell><TableCell>Group</TableCell><TableCell>Uploaded</TableCell>
                            </> : <TableCell>Document, and why it needs a review</TableCell>}
                        </TableRow>
                    </TableHead>
                    <TableBody>
                        {(queue.data?.items ?? []).map((item) => {
                            const type = item.document.document_type ?? item.predicted_type;
                            const shown = wide ? Math.max(0, 2 - item.document_reasons.length) : item.fields_flagged.length;
                            const why = <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, alignItems: "center", "& > div": { flexWrap: wide ? "nowrap" : "wrap" } }}>
                                {item.document_reasons.length > 0 && <ReasonChips reasons={item.document_reasons} />}
                                {/* On a wide screen one line per row: room for two chips, the other fields behind "+N". On a phone all of them. */}
                                {item.fields_flagged.slice(0, shown).map((f) => <Chip key={f} size="small" label={f} />)}
                                {item.fields_flagged.length > shown && (
                                    <Tooltip title={item.fields_flagged.slice(shown).join(", ")}>
                                        <Chip size="small" variant="outlined" label={`+${item.fields_flagged.length - shown}`} />
                                    </Tooltip>
                                )}
                                {!item.review_required && (
                                    <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, typography: "body2", color: "text.secondary" }}>
                                        <CheckIcon aria-hidden sx={{ fontSize: 16, color: "success.main" }} />no flags
                                    </Box>
                                )}
                            </Box>;
                            return (
                                <TableRow key={item.document.id} hover>
                                    <TableCell>
                                        <DocumentCell to={`/review/${item.document.id}`} filename={item.document.filename} details={[
                                            `${type ?? "no type yet"}${item.confidence === null ? "" : ` ${(item.confidence * 100).toFixed(1)}%`}`,
                                            item.document.access_group, formatDate(item.document.created_at),
                                        ]} />
                                        {!wide && <Box sx={{ my: 0.5 }}>{why}</Box>}
                                    </TableCell>
                                    {wide && <>
                                        <TableCell sx={NOWRAP}>{type ? humanize(type) : "–"}</TableCell>
                                        <TableCell><Confidence value={item.confidence} low={item.document_reasons.some((r) => r.code === "classification_low_confidence")} /></TableCell>
                                        <TableCell>{why}</TableCell>
                                        <TableCell sx={NOWRAP}>{item.document.access_group}</TableCell>
                                        <TableCell sx={{ ...NOWRAP, color: "text.secondary", fontSize: "0.8125rem" }}>{formatDate(item.document.created_at)}</TableCell>
                                    </>}
                                </TableRow>
                            );
                        })}
                        {queue.data && total === 0 && <TableRow><TableCell colSpan={wide ? 6 : 1}>Nothing to review.</TableCell></TableRow>}
                    </TableBody>
                </Table>
                <TablePagination
                    component="div"
                    data-testid="review-queue-pagination"
                    count={total}
                    page={page}
                    rowsPerPage={pageSize}
                    rowsPerPageOptions={[10, 25, 50, 100]}
                    onPageChange={(_, next) => setPage(next)}
                    onRowsPerPageChange={(e) => { setPageSize(Number(e.target.value)); setPage(0); }}
                />
            </TableContainer>
        </>
    );
}
