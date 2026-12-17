import { useState, type FormEvent } from "react";
import {
    Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Link, MenuItem, Paper, Switch, Tab, Table, TableBody, TableCell, TableContainer, TableHead, TablePagination, TableRow,
    Tabs, TextField, Typography,
} from "@mui/material";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { api } from "../api/client";
import type { ApiKeyInfo, AuditEvent, FailedRun, UserOut } from "../api/types";
import { Details, ErrorAlert, Loading, NOWRAP, PageTitle, formatDate, lastError } from "../components/common";
import { MONO } from "../theme";
import { useAuth } from "../auth/AuthContext";
import { useSignInOptions } from "../auth/companySignIn";

/** Every label of a form row above its field, so that the row reads alike. */
const FLOAT = { inputLabel: { shrink: true } };

/** Connects a user with a company account by its permanent id, or disconnects them. */
function CompanyAccountDialog({ user, canConnect, onClose }: { user: UserOut; canConnect: boolean; onClose: () => void }) {
    const queryClient = useQueryClient();
    const [subject, setSubject] = useState("");
    const save = useMutation({
        mutationFn: (id: string | null) => api.post<UserOut>(`/admin/users/${user.id}/company-account`, { subject: id }),
        onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["users"] }); onClose(); },
    });
    const connect = (e: FormEvent) => { e.preventDefault(); save.mutate(subject.trim()); };
    return (
        <Dialog open onClose={onClose} fullWidth maxWidth="sm">
            <DialogTitle>Company account of {user.email}</DialogTitle>
            <DialogContent>
                <Typography variant="body2" sx={{ mb: 2 }}>
                    {user.company_account
                        ? "This user signs in with a company account, and not with an AURORA password."
                        : "Not connected yet. Usually that happens by itself when the user signs in with the company account for the first time and the email address is the same."}
                    {" "}A change ends all of the user's sessions.
                </Typography>
                {canConnect && (
                    <Box component="form" id="company-account" onSubmit={connect}>
                        <TextField
                            size="small" fullWidth required label="Permanent id of the company account" value={subject} onChange={(e) => setSubject(e.target.value)}
                            helperText="Not the email address. The administrators of the company accounts know it." slotProps={{ htmlInput: { maxLength: 255 } }}
                        />
                    </Box>
                )}
                <ErrorAlert error={save.error} />
            </DialogContent>
            <DialogActions>
                <Button onClick={onClose}>Cancel</Button>
                {user.company_account && <Button color="error" disabled={save.isPending} onClick={() => save.mutate(null)}>Disconnect</Button>}
                {canConnect && <Button type="submit" form="company-account" disabled={save.isPending}>{user.company_account ? "Change" : "Connect"}</Button>}
            </DialogActions>
        </Dialog>
    );
}

/** An integration client's keys. Several can work at once, so that one can be replaced without a gap. */
function ApiKeysDialog({ user, onClose }: { user: UserOut; onClose: () => void }) {
    const queryClient = useQueryClient();
    const keys = useQuery({ queryKey: ["api-keys", user.id], queryFn: () => api.get<ApiKeyInfo[]>(`/admin/users/${user.id}/api-keys`) });
    const [asked, setAsked] = useState<ApiKeyInfo | null>(null);
    const revoke = useMutation({
        mutationFn: (key: ApiKeyInfo) => api.post(`/admin/api-keys/${key.id}/revoke`),
        onSuccess: () => { setAsked(null); queryClient.invalidateQueries({ queryKey: ["api-keys", user.id] }); },
    });
    return (
        <Dialog open onClose={onClose} fullWidth maxWidth="md">
            <DialogTitle>API keys of {user.email}</DialogTitle>
            <DialogContent>
                <ErrorAlert error={keys.error} />
                <ErrorAlert error={revoke.error} />
                {asked && (
                    <Alert severity="warning" sx={{ mb: 2 }} action={<>
                        <Button color="inherit" onClick={() => setAsked(null)}>Keep</Button>
                        <Button color="inherit" disabled={revoke.isPending} onClick={() => revoke.mutate(asked)}>Revoke for good</Button>
                    </>}>
                        A system that still uses the key {asked.prefix}… is refused at once.
                    </Alert>
                )}
                {keys.isPending && <Loading />}
                {keys.data && (
                    <TableContainer>
                        <Table size="small">
                            <TableHead><TableRow><TableCell>Name</TableCell><TableCell>Begins with</TableCell><TableCell>Created</TableCell><TableCell>Last used</TableCell><TableCell /></TableRow></TableHead>
                            <TableBody>
                                {keys.data.map((k) => (
                                    <TableRow key={k.id}>
                                        <TableCell>{k.name}</TableCell><TableCell><code>{k.prefix}</code></TableCell>
                                        <TableCell>{formatDate(k.created_at)}</TableCell><TableCell>{formatDate(k.last_used_at)}</TableCell>
                                        <TableCell>{k.revoked_at
                                            ? `revoked ${formatDate(k.revoked_at)}`
                                            : <Button size="small" color="error" aria-label={`revoke ${k.prefix}`} onClick={() => { revoke.reset(); setAsked(k); }}>Revoke</Button>}</TableCell>
                                    </TableRow>
                                ))}
                                {keys.data.length === 0 && <TableRow><TableCell colSpan={5}>No keys yet.</TableCell></TableRow>}
                            </TableBody>
                        </Table>
                    </TableContainer>
                )}
            </DialogContent>
            <DialogActions><Button onClick={onClose}>Close</Button></DialogActions>
        </Dialog>
    );
}

function Users() {
    const queryClient = useQueryClient();
    const users = useQuery({ queryKey: ["users"], queryFn: () => api.get<UserOut[]>("/admin/users") });
    const [form, setForm] = useState({ email: "", display_name: "", role: "reviewer", access_groups: "", password: "" });
    const [apiKey, setApiKey] = useState<string | null>(null);
    const [connecting, setConnecting] = useState<UserOut | null>(null);
    const [keysOf, setKeysOf] = useState<UserOut | null>(null);
    const company = useSignInOptions().data?.company ?? false;
    const refresh = () => queryClient.invalidateQueries({ queryKey: ["users"] });
    const create = useMutation({
        mutationFn: () => api.post<UserOut>("/admin/users", {
            ...form,
            access_groups: form.access_groups.split(",").map((g) => g.trim()).filter(Boolean),
            password: form.role === "integration" ? null : form.password || null,
        }),
        onSuccess: () => { refresh(); setForm({ email: "", display_name: "", role: "reviewer", access_groups: "", password: "" }); },
    });
    const toggle = useMutation({ mutationFn: (u: UserOut) => api.patch(`/admin/users/${u.id}`, { is_active: !u.is_active }), onSuccess: refresh });
    const unlock = useMutation({ mutationFn: (u: UserOut) => api.post(`/admin/users/${u.id}/unlock`), onSuccess: refresh });
    const endSessions = useMutation({ mutationFn: (u: UserOut) => api.post(`/admin/users/${u.id}/revoke-sessions`), onSuccess: refresh });
    const newKey = useMutation({
        mutationFn: (u: UserOut) => api.post<{ api_key: string }>(`/admin/users/${u.id}/api-keys`, { name: `key-${new Date().toISOString().slice(0, 10)}` }),
        onSuccess: (r, u) => { setApiKey(r.api_key); queryClient.invalidateQueries({ queryKey: ["api-keys", u.id] }); },
    });
    const submit = (e: FormEvent) => { e.preventDefault(); create.mutate(); };

    return (
        <>
            <ErrorAlert error={users.error} />
            <ErrorAlert error={lastError(create, toggle, unlock, endSessions, newKey)} />
            {apiKey && <Alert severity="warning" sx={{ mb: 2 }} onClose={() => setApiKey(null)}>New API key (shown once, store it securely): <code>{apiKey}</code></Alert>}
            <Paper component="form" onSubmit={submit} sx={{ p: 2.5, mb: 2, display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "repeat(2, minmax(0, 1fr))", md: "repeat(3, minmax(0, 1fr))", lg: "minmax(0, 1.3fr) minmax(0, 1.2fr) minmax(0, 0.9fr) minmax(0, 1.3fr) minmax(0, 1.3fr) auto" }, gap: 2, alignItems: "center", "& .MuiInputBase-root": { minHeight: 40 } }}>
                <Typography variant="subtitle1" component="h2" sx={{ gridColumn: "1 / -1" }}>New user</Typography>
                <TextField size="small" slotProps={FLOAT} type="email" autoComplete="off" label="Email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
                <TextField size="small" slotProps={FLOAT} label="Name" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} required />
                <TextField size="small" slotProps={FLOAT} select label="Role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} >
                    {["admin", "reviewer", "reader", "integration"].map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
                </TextField>
                <TextField size="small" slotProps={FLOAT} label="Groups" placeholder="finance, social-services" value={form.access_groups} onChange={(e) => setForm({ ...form, access_groups: e.target.value })} />
                {form.role !== "integration" && <TextField size="small" type="password" autoComplete="new-password" slotProps={{ ...FLOAT, htmlInput: { minLength: 12 } }} label={company ? "Initial password (≥ 12, optional)" : "Initial password (≥ 12)"} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required={!company} />}
                <Button type="submit" variant="contained" disabled={create.isPending} sx={{ justifySelf: { xs: "start", md: "end" }, alignSelf: "end", gridColumn: { md: "3", lg: "auto" }, height: 40, minWidth: 140 }}>Create user</Button>
            </Paper>
            <TableContainer component={Paper}>
                <Table size="small">
                    <TableHead><TableRow><TableCell>Email</TableCell><TableCell>Role</TableCell><TableCell>Groups</TableCell><TableCell>Active</TableCell><TableCell>Created</TableCell><TableCell /></TableRow></TableHead>
                    <TableBody>
                        {(users.data ?? []).map((u) => (
                            <TableRow key={u.id}>
                                <TableCell><Box sx={{ fontWeight: 500 }}>{u.email}</Box><Typography variant="caption" color="textSecondary" sx={{ display: "block" }}>{u.display_name}</Typography></TableCell>
                                <TableCell><Chip size="small" color="primary" label={u.role} /></TableCell>
                                <TableCell>{u.access_groups.join(", ") || "–"}</TableCell>
                                <TableCell>
                                    <Switch checked={u.is_active} disabled={toggle.isPending} onChange={() => toggle.mutate(u)} slotProps={{ input: { "aria-label": `${u.email} is active` } }} />
                                    {u.locked_until && <Chip size="small" color="warning" label={`Locked until ${formatDate(u.locked_until)}`} />}
                                    {u.company_account && <Chip size="small" variant="outlined" label="Company account" />}
                                </TableCell>
                                <TableCell sx={{ ...NOWRAP, color: "text.secondary", fontSize: "0.8125rem" }}>{formatDate(u.created_at)}</TableCell>
                                <TableCell align="right" sx={{ whiteSpace: "nowrap", "& .MuiButton-root": { ml: 1, my: 0.25, width: 120 } }}>
                                    {u.locked_until && <Button size="small" variant="outlined" disabled={unlock.isPending} onClick={() => unlock.mutate(u)}>Unlock</Button>}
                                    {u.role === "integration"
                                        ? <>
                                            <Button size="small" variant="outlined" disabled={newKey.isPending} onClick={() => newKey.mutate(u)}>New API key</Button>
                                            <Button size="small" variant="outlined" onClick={() => setKeysOf(u)}>All keys</Button>
                                        </>
                                        : <Button size="small" variant="outlined" disabled={endSessions.isPending} onClick={() => endSessions.mutate(u)}>End sessions</Button>}
                                    {u.role !== "integration" && (company || u.company_account) && <Button size="small" variant="outlined" onClick={() => setConnecting(u)}>Company account</Button>}
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </TableContainer>
            {keysOf && <ApiKeysDialog user={keysOf} onClose={() => setKeysOf(null)} />}
            {connecting && <CompanyAccountDialog user={connecting} canConnect={company} onClose={() => setConnecting(null)} />}
        </>
    );
}

const AUDIT_PAGE = 100;

function Audit() {
    const [page, setPage] = useState(0);
    const [action, setAction] = useState("");
    const [filter, setFilter] = useState("");
    const events = useQuery({
        queryKey: ["audit", filter, page],
        placeholderData: keepPreviousData,
        queryFn: () => api.get<AuditEvent[]>(`/admin/audit-events?limit=${AUDIT_PAGE}&offset=${page * AUDIT_PAGE}${filter ? `&action=${encodeURIComponent(filter)}` : ""}`),
    });
    const shown = events.data?.length ?? 0;
    return (
        <>
            <Box component="form" onSubmit={(e) => { e.preventDefault(); setPage(0); setFilter(action.trim()); }} sx={{ display: "flex", gap: 1, mb: 2 }}>
                <TextField size="small" label="Action (e.g. review.approve, auth.login)" value={action} onChange={(e) => setAction(e.target.value)} sx={{ minWidth: { md: 360 }, flexGrow: { xs: 1, md: 0 } }} />
                <Button type="submit" variant="outlined">Filter</Button>
            </Box>
            <ErrorAlert error={events.error} />
            <Typography variant="caption" color="textSecondary">The audit log is append-only: the database rejects updates and deletes.</Typography>
            <TableContainer component={Paper}>
                <Table size="small">
                    <TableHead><TableRow><TableCell>When</TableCell><TableCell>Actor</TableCell><TableCell>Action</TableCell><TableCell>Resource</TableCell><TableCell>Outcome</TableCell><TableCell>Details</TableCell><TableCell>Request</TableCell></TableRow></TableHead>
                    <TableBody>
                        {(events.data ?? []).map((e) => (
                            <TableRow key={e.id}>
                                <TableCell sx={NOWRAP}>{formatDate(e.occurred_at)}</TableCell>
                                <TableCell>{e.actor_label}<Typography variant="caption" sx={{ display: "block" }}>{e.actor_type}</Typography></TableCell>
                                <TableCell>{e.action}</TableCell>
                                <TableCell>{e.resource_type === "document" && e.resource_id ? <Link component={RouterLink} to={`/documents/${e.resource_id}`}>{e.resource_type}</Link> : e.resource_type}</TableCell>
                                <TableCell><Chip size="small" label={e.outcome} color={e.outcome === "success" ? "default" : "warning"} /></TableCell>
                                <TableCell><Details details={e.details} /></TableCell>
                                <TableCell sx={{ fontFamily: MONO, fontSize: 12 }}>{e.request_id?.slice(0, 8)}</TableCell>
                            </TableRow>
                        ))}
                        {events.data?.length === 0 && <TableRow><TableCell colSpan={7}>No events{page ? " on this page" : filter ? ` with the action ${filter}` : ""}.</TableCell></TableRow>}
                    </TableBody>
                </Table>
                {/* The API doesn't count the log, which only grows: the last page is the one that isn't full. */}
                <TablePagination
                    component="div" count={shown < AUDIT_PAGE ? page * AUDIT_PAGE + shown : -1} page={page} rowsPerPage={AUDIT_PAGE} rowsPerPageOptions={[]}
                    onPageChange={(_, next) => setPage(next)}
                />
            </TableContainer>
        </>
    );
}

function FailedRuns() {
    const runs = useQuery({ queryKey: ["failed-runs"], queryFn: () => api.get<FailedRun[]>("/admin/failed-runs") });
    return (
        <>
            <ErrorAlert error={runs.error} />
            <Typography variant="body2" color="textSecondary" gutterBottom>
                Runs that exhausted their retries or failed permanently (the dead-letter view). Reprocess from the document page after fixing the cause.
            </Typography>
            <TableContainer component={Paper}>
                <Table size="small">
                    <TableHead><TableRow><TableCell>Document</TableCell><TableCell>Run</TableCell><TableCell>Stages</TableCell><TableCell>Error</TableCell><TableCell>Failed</TableCell></TableRow></TableHead>
                    <TableBody>
                        {(runs.data ?? []).map((f) => (
                            <TableRow key={f.run.id}>
                                <TableCell><Link component={RouterLink} to={`/documents/${f.document.id}`}>{f.document.filename}</Link></TableCell>
                                <TableCell>#{f.run.run_number}</TableCell>
                                <TableCell>{f.stages.map((s) => `${s.stage}: ${s.status} (${s.attempts}/${s.max_attempts})`).join(" · ")}</TableCell>
                                <TableCell sx={{ maxWidth: 420 }}>{f.run.error}</TableCell>
                                <TableCell>{formatDate(f.run.finished_at)}</TableCell>
                            </TableRow>
                        ))}
                        {runs.data?.length === 0 && <TableRow><TableCell colSpan={5}>No failed runs.</TableCell></TableRow>}
                    </TableBody>
                </Table>
            </TableContainer>
        </>
    );
}

export function AdminPage() {
    const { can } = useAuth();
    const [tab, setTab] = useState("audit");
    return (
        <>
            <PageTitle title="Administration" />
            <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
                <Tab value="audit" label="Audit log" />
                {can("operations:manage") && <Tab value="failed" label="Failed runs" />}
                {can("users:manage") && <Tab value="users" label="Users & API keys" />}
            </Tabs>
            {tab === "audit" && <Audit />}
            {tab === "failed" && can("operations:manage") && <FailedRuns />}
            {tab === "users" && can("users:manage") && <Users />}
        </>
    );
}
