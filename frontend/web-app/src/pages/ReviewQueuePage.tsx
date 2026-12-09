import { Chip, Link, Paper, Table, TableBody, TableCell, TableHead, TableRow } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { api } from "../api/client";
import type { QueueItem } from "../api/types";
import { Confidence, ErrorAlert, PageTitle, ReasonChips, formatDate } from "../components/common";

export function ReviewQueuePage() {
    const queue = useQuery({ queryKey: ["review-queue"], queryFn: () => api.get<QueueItem[]>("/review/queue"), refetchInterval: 10_000 });
    return (
        <>
            <PageTitle title="Review queue" subtitle="Documents awaiting a human decision. Flagged documents are listed first." />
            <ErrorAlert error={queue.error} />
            <Paper>
                <Table size="small" data-testid="review-queue">
                    <TableHead>
                        <TableRow>
                            <TableCell>Document</TableCell><TableCell>Predicted type</TableCell><TableCell>Confidence</TableCell>
                            <TableCell>Why review?</TableCell><TableCell>Group</TableCell><TableCell>Uploaded</TableCell>
                        </TableRow>
                    </TableHead>
                    <TableBody>
                        {(queue.data ?? []).map((item) => (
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
                        {queue.data?.length === 0 && <TableRow><TableCell colSpan={6}>Nothing to review.</TableCell></TableRow>}
                    </TableBody>
                </Table>
            </Paper>
        </>
    );
}
