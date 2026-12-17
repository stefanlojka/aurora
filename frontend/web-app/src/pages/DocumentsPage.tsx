import { useEffect, useRef, useState } from "react";
import {
    Alert, Box, Button, Link, MenuItem, Paper, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow, TextField, Typography,
} from "@mui/material";
import CloudUploadIcon from "@mui/icons-material/CloudUpload";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { ApiError, api, errorMessage } from "../api/client";
import type { DocumentList, SearchHit, SearchResults } from "../api/types";
import { humanize, DocumentCell, ROW_LINK, ErrorAlert, PROCESSING, PageTitle, StatusChip, formatBytes, formatDate, useWide } from "../components/common";
import { useAuth } from "../auth/AuthContext";

const SNIPPET = { fontFamily: "monospace", fontSize: 12 };

/** Search snippets use <<…>> markers; split them into React elements (never innerHTML). */
function Snippet({ text }: { text: string }) {
    return <>{text.split(/<<(.*?)>>/gs).map((part, i) =>
        i % 2 ? <mark key={i}>{part}</mark> : <span key={i}>{part}</span>)}</>;
}

/** Where the document matches: in its file name, in values, in the text of the page. */
function Matches({ hit }: { hit: SearchHit }) {
    return (
        <Box sx={{ ...SNIPPET, overflowWrap: "anywhere" }}>
            {hit.in_filename && <div><b>file name</b></div>}
            {hit.fields.map((f) => <div key={f.name}><b>{f.name.replaceAll("_", " ")}:</b> {f.value}</div>)}
            {hit.snippet && <div><Snippet text={hit.snippet} /></div>}
        </Box>
    );
}

function UploadPanel() {
    const { me } = useAuth();
    const queryClient = useQueryClient();
    const input = useRef<HTMLInputElement>(null);
    const [group, setGroup] = useState(me?.access_groups[0] ?? "");
    const [messages, setMessages] = useState<{ severity: "success" | "error" | "info"; text: string; link?: string }[]>([]);
    const upload = useMutation({
        mutationFn: async (files: File[]) => {
            const out: typeof messages = [];
            for (const file of files) {
                const form = new FormData();
                form.append("file", file);
                if (group) form.append("access_group", group);
                try {
                    const res = await api.upload<{ document: { id: string } }>("/documents", form);
                    out.push({ severity: "success", text: `${file.name}: accepted for processing`, link: `/documents/${res.document.id}` });
                } catch (err) {
                    if (err instanceof ApiError && err.status === 401) break; // the session has ended
                    const existing = err instanceof ApiError ? (err.details["existing_document_id"] as string | undefined) : undefined;
                    out.push(existing
                        ? { severity: "info", text: `${file.name}: already uploaded`, link: `/documents/${existing}` }
                        : { severity: "error", text: `${file.name}: ${errorMessage(err)}` });
                }
            }
            return out;
        },
        onSuccess: (out) => {
            setMessages(out);
            queryClient.invalidateQueries({ queryKey: ["documents"] });
        },
    });

    return (
        <Paper
            sx={{ p: 2, mb: 2, borderStyle: "dashed" }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); if (e.dataTransfer.files.length && !upload.isPending) upload.mutate(Array.from(e.dataTransfer.files)); }}
        >
            <Box sx={{ display: "flex", gap: 2, alignItems: "center", flexWrap: "wrap" }}>
                <CloudUploadIcon color="action" />
                <Typography sx={{ flexGrow: 1 }}>Drop PDF, PNG, JPEG or TIFF files here, or</Typography>
                <TextField select size="small" label="Access group" value={group} onChange={(e) => setGroup(e.target.value)} sx={{ minWidth: 180 }}>
                    {(me?.access_groups ?? []).map((g) => <MenuItem key={g} value={g}>{g}</MenuItem>)}
                </TextField>
                <Button variant="contained" onClick={() => input.current?.click()} disabled={upload.isPending}>Choose files</Button>
                <input
                    ref={input} type="file" hidden multiple data-testid="upload-input"
                    accept="application/pdf,image/png,image/jpeg,image/tiff"
                    onChange={(e) => {
                        const files = Array.from(e.target.files ?? []);
                        if (files.length) upload.mutate(files);
                        e.target.value = "";
                    }}
                />
            </Box>
            {messages.map((m, i) => (
                <Alert key={i} severity={m.severity} sx={{ mt: 1 }}>
                    {m.text} {m.link && <Link component={RouterLink} to={m.link}>open</Link>}
                </Alert>
            ))}
        </Paper>
    );
}

/** Page state for a list whose size can shrink under the user (documents deleted, queue resolved). */
function usePaging(total: number, initialSize: number) {
    const [page, setPage] = useState(0);
    const [pageSize, setPageSize] = useState(initialSize);
    useEffect(() => {
        const last = Math.max(0, Math.ceil(total / pageSize) - 1);
        if (page > last) setPage(last);
    }, [total, page, pageSize]);
    return { page, setPage, pageSize, setPageSize };
}

function Pager({ total, paging, testId }: { total: number; paging: ReturnType<typeof usePaging>; testId: string }) {
    return (
        <TablePagination
            component="div"
            data-testid={testId}
            count={total}
            page={paging.page}
            rowsPerPage={paging.pageSize}
            rowsPerPageOptions={[10, 25, 50, 100]}
            onPageChange={(_, next) => paging.setPage(next)}
            onRowsPerPageChange={(e) => { paging.setPageSize(Number(e.target.value)); paging.setPage(0); }}
        />
    );
}

export function DocumentsPage() {
    const { can } = useAuth();
    // Below 1200 px the details stand under the file name, as on a phone, so that the list fits.
    const wide = useWide("lg");
    const [query, setQuery] = useState("");
    const [search, setSearch] = useState("");
    const [docsTotal, setDocsTotal] = useState(0);
    const [hitsTotal, setHitsTotal] = useState(0);
    const docPaging = usePaging(docsTotal, 25);
    const hitPaging = usePaging(hitsTotal, 25);
    const docs = useQuery({
        queryKey: ["documents", docPaging.page, docPaging.pageSize],
        queryFn: () => api.get<DocumentList>(`/documents?limit=${docPaging.pageSize}&offset=${docPaging.page * docPaging.pageSize}`),
        placeholderData: keepPreviousData,
        // Poll while anything is still being processed.
        refetchInterval: (q) => (q.state.data?.items.some((d) => PROCESSING.includes(d.status)) ? 2_000 : 15_000),
    });
    const hits = useQuery({
        queryKey: ["search", search, hitPaging.page, hitPaging.pageSize],
        // Not in the address: the web server logs those, and people search for patients' names.
        queryFn: () => api.post<SearchResults>(
            "/documents/search", { q: search, limit: hitPaging.pageSize, offset: hitPaging.page * hitPaging.pageSize }),
        enabled: search.length >= 2,
        placeholderData: keepPreviousData,
    });
    useEffect(() => { if (docs.data) setDocsTotal(docs.data.total); }, [docs.data]);
    useEffect(() => { if (hits.data) setHitsTotal(hits.data.total); }, [hits.data]);

    // While a search is too short to run, `hits` still holds the previous one's matches.
    const found = search.length >= 2 ? hits.data : undefined;

    return (
        <>
            <PageTitle title="Documents" subtitle={docs.data ? `${docs.data.total} documents` : undefined} />
            {can("documents:upload") && <UploadPanel />}
            <Box component="form" onSubmit={(e) => { e.preventDefault(); hitPaging.setPage(0); setSearch(query.trim()); }} sx={{ display: "flex", gap: 1, mb: 2 }}>
                <TextField size="small" fullWidth label="Search in text, values and file names" placeholder='"Quotation marks" search exactly' value={query} onChange={(e) => setQuery(e.target.value)} />
                <Button type="submit" variant="contained" sx={{ flexShrink: { xs: 0, md: 1 }, px: 2.5 }}>Search</Button>
                {search && <Button sx={{ flexShrink: { xs: 0, md: 1 } }} onClick={() => { setSearch(""); setQuery(""); }}>Clear</Button>}
            </Box>
            <ErrorAlert error={docs.error ?? hits.error} />
            {search ? (
                <TableContainer component={Paper}>
                    <Table size="small">
                        <TableHead><TableRow><TableCell>Document</TableCell>{wide && <><TableCell>Page</TableCell><TableCell>Match</TableCell></>}</TableRow></TableHead>
                        <TableBody>
                            {search.length < 2 && <TableRow><TableCell colSpan={wide ? 3 : 1}>Type at least two characters.</TableCell></TableRow>}
                            {(found?.items ?? []).map((h) => (
                                <TableRow key={`${h.document.id}-${h.page_number}`} hover {...ROW_LINK}>
                                    <TableCell>
                                        <DocumentCell to={`/documents/${h.document.id}`} filename={h.document.filename} details={h.page_number === null ? [] : [`page ${h.page_number}`]} />
                                        {!wide && <Box sx={{ mt: 0.5 }}><Matches hit={h} /></Box>}
                                    </TableCell>
                                    {wide && <><TableCell>{h.page_number ?? "–"}</TableCell><TableCell><Matches hit={h} /></TableCell></>}
                                </TableRow>
                            ))}
                            {found?.total === 0 && <TableRow><TableCell colSpan={wide ? 3 : 1}>No matches.</TableCell></TableRow>}
                        </TableBody>
                    </Table>
                    <Pager total={found ? hitsTotal : 0} paging={hitPaging} testId="search-pagination" />
                </TableContainer>
            ) : (
                <TableContainer component={Paper}>
                    <Table size="small" data-testid="documents-table">
                        <TableHead>
                            <TableRow>
                                <TableCell>File</TableCell><TableCell>Status</TableCell>
                                {wide && <>
                                    <TableCell>Type</TableCell><TableCell>Group</TableCell>
                                    <TableCell align="right">Pages</TableCell><TableCell align="right">Size</TableCell><TableCell>Uploaded</TableCell>
                                </>}
                            </TableRow>
                        </TableHead>
                        <TableBody>
                            {(docs.data?.items ?? []).map((d) => {
                                const type = d.document_type ? humanize(d.document_type) : (d.predicted_type
                                    ? <>{humanize(d.predicted_type)} <Typography component="span" variant="caption" color="textDisabled">(predicted)</Typography></>
                                    : null);
                                return (
                                    <TableRow key={d.id} hover {...ROW_LINK}>
                                        <TableCell>
                                            <DocumentCell compact={!wide} to={`/documents/${d.id}`} filename={d.filename} details={[
                                                type ?? "no type yet", d.access_group, ...(d.page_count ? [`${d.page_count} ${d.page_count === 1 ? "page" : "pages"}`] : []),
                                                formatBytes(d.size_bytes), formatDate(d.created_at),
                                            ]} />
                                        </TableCell>
                                        <TableCell><StatusChip status={d.status} /></TableCell>
                                        {wide && <>
                                            <TableCell>{type ?? "–"}</TableCell>
                                            <TableCell>{d.access_group}</TableCell>
                                            <TableCell align="right">{d.page_count ?? "–"}</TableCell>
                                            <TableCell align="right">{formatBytes(d.size_bytes)}</TableCell>
                                            <TableCell sx={{ color: "text.secondary", fontSize: "0.8125rem" }}>{formatDate(d.created_at)}</TableCell>
                                        </>}
                                    </TableRow>
                                );
                            })}
                            {docs.data?.items.length === 0 && <TableRow><TableCell colSpan={wide ? 7 : 2}>No documents yet.</TableCell></TableRow>}
                        </TableBody>
                    </Table>
                    <Pager total={docsTotal} paging={docPaging} testId="documents-pagination" />
                </TableContainer>
            )}
        </>
    );
}
