import { Chip, Link, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow } from "@mui/material";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link as RouterLink } from "react-router";
import { api } from "../api/client";
import type { ReviewQueue } from "../api/types";
import { Confidence, ErrorAlert, PageTitle, ReasonChips, formatDate } from "../components/common";

export function ReviewQueuePage() {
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
                            <TableCell>Document</TableCell><TableCell>Predicted type</TableCell><TableCell>Confidence</TableCell>
                            <TableCell>Why review?</TableCell><TableCell>Group</TableCell><TableCell>Uploaded</TableCell>
                        </TableRow>
                    </TableHead>
                    <TableBody>
                        {(queue.data?.items ?? []).map((item) => (
                            <TableRow key={item.document.id} hover>
                                <TableCell><Link component={RouterLink} to={`/review/${item.document.id}`}>{item.document.filename}</Link></TableCell>
                                <TableCell>{item.document.document_type ?? item.predicted_type ?? "–"}</TableCell>
                                <TableCell><Confidence value={item.confidence} /></TableCell>
                                <TableCell>
                                    <ReasonChips reasons={item.document_reasons} />
                                    {item.fields_flagged.map((f) => <Chip key={f} size="small" label={f} sx={{ mr: 0.5, mt: 0.5 }} />)}
                                    {!item.review_required && <Chip size="small" color="success" variant="outlined" label="no flags: confirm and approve" />}
                                </TableCell>
                                <TableCell>{item.document.access_group}</TableCell>
                                <TableCell>{formatDate(item.document.created_at)}</TableCell>
                            </TableRow>
                        ))}
                        {queue.data && total === 0 && <TableRow><TableCell colSpan={6}>Nothing to review.</TableCell></TableRow>}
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
