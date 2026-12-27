import { Alert, Box, Chip, CircularProgress, LinearProgress, Link, Tooltip, Typography, useMediaQuery, type ChipProps, type Theme } from "@mui/material";
import { Component, useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { errorMessage } from "../api/client";
import { MONO } from "../theme";
import type { DocumentStatus, Field, Reason, Routing } from "../api/types";

const STATUS_COLOR: Record<DocumentStatus, ChipProps["color"]> = {
    RECEIVED: "default",
    QUEUED: "default",
    OCR_RUNNING: "info",
    OCR_COMPLETED: "info",
    INFERENCE_RUNNING: "info",
    IN_REVIEW: "primary",
    APPROVED: "success",
    REJECTED: "default",
    FAILED: "error",
};

/** A machine name as people read it: `medical_certificate` → "Medical certificate". */
export function humanize(name: string) {
    const words = name.replaceAll("_", " ").replace(/^test /, "");
    return words.charAt(0).toUpperCase() + words.slice(1);
}

export const PROCESSING: DocumentStatus[] = ["RECEIVED", "QUEUED", "OCR_RUNNING", "OCR_COMPLETED", "INFERENCE_RUNNING"];

const DOT: Record<string, string> = { default: "#98a2b3", info: "#0284c7", primary: "#3b5bdb", success: "#16a34a", error: "#dc2626", warning: "#d97706", secondary: "#7c3aed" };

export function StatusChip({ status }: { status: DocumentStatus }) {
    return (
        <Box component="span" data-testid="status-chip" sx={{ display: "inline-flex", alignItems: "center", gap: 0.875, fontSize: "0.8125rem", whiteSpace: "nowrap", "&::before": {
            content: '""', width: 8, height: 8, borderRadius: "50%", flexShrink: 0, boxSizing: "border-box",
            ...(PROCESSING.includes(status) ? { border: "2px solid", borderColor: DOT[STATUS_COLOR[status] ?? "default"] } : { bgcolor: DOT[STATUS_COLOR[status] ?? "default"] }),
        } }}>{status.replace("_", " ").toLowerCase()}</Box>
    );
}

/** `low` marks a value already known to be below its threshold, when the threshold itself isn't at hand. */
export function Confidence({ value, threshold, low = false }: { value: number | null; threshold?: number | null; low?: boolean }) {
    if (value === null || value === undefined) return <Typography variant="body2" color="textSecondary">–</Typography>;
    const below = low || (threshold !== undefined && threshold !== null && value < threshold);
    return (
        <Tooltip title={threshold ? `threshold ${threshold.toFixed(3)}` : ""}>
            <Box sx={{ display: "inline-flex", alignItems: "center", gap: 1 }}>
                <Typography variant="body2" color={below ? "warning" : "textPrimary"} sx={{ width: "3.4em", fontWeight: below ? 600 : 500, fontVariantNumeric: "tabular-nums" }}>
                    {(value * 100).toFixed(1)}%
                </Typography>
                <LinearProgress aria-hidden variant="determinate" value={value * 100} color={below ? "warning" : "primary"} sx={{ width: 64, height: 6, borderRadius: 3, flexShrink: 0 }} />
            </Box>
        </Tooltip>
    );
}

/** `explain` writes the explanations out: touch has no mouse for the tooltips. The keyboard reaches them with Tab. */
export function ReasonChips({ reasons, explain = false }: { reasons: Reason[]; explain?: boolean }) {
    return (
        <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap" }}>
            {reasons.map((r, i) => (
                <Tooltip key={i} title={r.message} describeChild>
                    <Chip size="small" tabIndex={explain ? undefined : 0} variant="outlined" color={r.code.includes("error") || r.code.includes("missing") ? "error" : "warning"} label={r.code.replaceAll("_", " ")} />
                </Tooltip>
            ))}
            {explain && reasons.map((r, i) => <Typography key={i} variant="caption" sx={{ width: "100%" }}>{r.message}</Typography>)}
        </Box>
    );
}

/** Why a vendor without a label on the invoice isn't flagged. */
export function KnownSupplier({ field, routing }: { field: Field; routing?: Routing | null }) {
    if (field.name !== "vendor_name" || field.status === "corrected") return null;
    const why = routing?.known_supplier_invoices
        ? `Known supplier: confirmed on ${routing.known_supplier_invoices} earlier invoices with this account`
        : routing?.vendor_settled_by_letterhead ? "No label names the vendor: this name stands at the top of the page"
        : routing?.vendor_settled_by_signs && "No label names the vendor: several signs on the invoice agree on this name, such as who is paid and the web address";
    return why ? <Typography variant="caption" color="textSecondary" component="div">{why}</Typography> : null;
}

/** Why a type the model is unsure of isn't flagged. */
export function TypeShown({ routing }: { routing?: Routing | null }) {
    if (!routing?.type_settled_by_evidence) return null;
    return <Typography variant="caption" color="textSecondary" component="div">The page itself shows the type: it says invoice, and has a number, a date and a total that adds up</Typography>;
}

export function ErrorAlert({ error }: { error: unknown }) {
    if (!error) return null;
    return <Alert severity="error" sx={{ my: 1 }}>{errorMessage(error)}</Alert>;
}

/** The error of the action the user tried last. An earlier one's is over as soon as the next begins. */
export function lastError(...actions: { submittedAt: number; error: unknown }[]): unknown {
    return actions.reduce((last, action) => (action.submittedAt > last.submittedAt ? action : last)).error;
}

export function Loading() {
    return <Box sx={{ p: 4, textAlign: "center" }}><CircularProgress aria-label="loading" /></Box>;
}

/** Shows `fallback` instead of a blank window when a page fails. Another page (`at`) is tried again. */
export class ErrorBoundary extends Component<{ at?: string; fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
    state = { failed: false };

    static getDerivedStateFromError() {
        return { failed: true };
    }

    componentDidUpdate(before: { at?: string }) {
        if (this.state.failed && before.at !== this.props.at) this.setState({ failed: false });
    }

    render() {
        return this.state.failed ? this.props.fallback : this.props.children;
    }
}

/** The browser tab's title. It ends up in the browser history, so it names the page, never a document. */
export function useTabTitle(title: string) {
    useEffect(() => { document.title = `${title} · AURORA`; }, [title]);
}

export function PageTitle({ title, eyebrow, tabTitle, subtitle, actions }: { title: string; eyebrow?: string; tabTitle?: string; subtitle?: ReactNode; actions?: ReactNode }) {
    useTabTitle(tabTitle ?? title);
    return (
        <Box sx={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", mb: 3, gap: 2, flexWrap: "wrap" }}>
            <Box sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <Typography variant="h5" component="h1" aria-label={eyebrow ? `${eyebrow}: ${title}` : undefined}>
                    {eyebrow && (
                        <Box component="span" sx={{ display: "block", mb: 0.5, typography: "overline", color: "primary.main" }}>
                            {eyebrow}
                        </Box>
                    )}
                    {title}
                </Typography>
                {subtitle && <Typography variant="body2" color="textSecondary" sx={{ mt: 0.5 }}>{subtitle}</Typography>}
            </Box>
            {actions && <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>{actions}</Box>}
        </Box>
    );
}

/**
 * False on a phone or an upright tablet: the menu hides, and the lists show fewer columns.
 * With "lg" also on a tablet held sideways, where a page doesn't fit beside its fields, and with
 * "xl" on most laptops, where the models' eleven columns don't fit beside the menu.
 */
export function useWide(from: "md" | "lg" | "xl" = "md"): boolean {
    return useMediaQuery((t: Theme) => t.breakpoints.up(from));
}

/** A document's name in a list. In a narrow window the columns that don't fit follow as `details`. */
/** `compact` shows the details under the name even on a wide screen, for a list that has no room for their columns. */
export function DocumentCell({ to, filename, details, compact = false }: { to: string; filename: string; details: ReactNode[]; compact?: boolean }) {
    const wide = useWide() && !compact;
    if (wide) return <Link component={RouterLink} to={to} title={filename} sx={{ display: "block", maxWidth: 280, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{filename}</Link>;
    return (
        <Box sx={{ overflowWrap: "anywhere" }}>
            <Link component={RouterLink} to={to} sx={{ display: "inline-block", py: 0.5 }}>{filename}</Link>
            <Typography variant="caption" color="textSecondary" sx={{ display: "block" }}>
                {details.map((d, i) => <span key={i}>{i > 0 && " · "}{d}</span>)}
            </Typography>
        </Box>
    );
}

/**
 * Makes a whole row of a list open what its first link opens, so that a click anywhere in the row works. The link
 * stays the one place a keyboard or a screen reader uses; a click on a control or one that selects text is left alone,
 * and with Cmd, Ctrl or the middle button the page opens in a new tab, as from the link itself.
 */
function openRow(event: MouseEvent<HTMLElement>) {
    if (event.button > 1 || (event.target as HTMLElement).closest("a, button, input, select, textarea, [role=button]")) return;
    if (window.getSelection()?.toString()) return;
    const link = event.currentTarget.querySelector<HTMLAnchorElement>("a[href]");
    if (!link) return;
    if (event.metaKey || event.ctrlKey || event.button === 1) window.open(link.href, "_blank", "noopener");
    else link.click();
}

export const ROW_LINK = { onClick: openRow, onAuxClick: openRow, sx: { cursor: "pointer" } } as const;

export function formatDate(iso: string | null | undefined): string {
    return iso ? new Date(iso).toLocaleString() : "–";
}

export function formatBytes(n: number): string {
    return n < 1024 * 1024 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** The product's name, as a wordmark. */
export function Brand({ size = 28 }: { size?: number }) {
    return <Typography component="span" sx={{ fontWeight: 700, letterSpacing: "0.12em", fontSize: size * 0.55, lineHeight: 1, color: "inherit" }}>AURORA</Typography>;
}

/** For a date in a table: one line. */
export const NOWRAP = { whiteSpace: "nowrap" } as const;

const LONG = 48;
const SHOWN = 3;

/** An audit event's details as name and value pairs: the first few, the rest on request. A long value is cut short; hovering shows all of it. */
export function Details({ details }: { details: Record<string, unknown> }) {
    const [all, setAll] = useState(false);
    const entries = Object.entries(details);
    if (entries.length === 0) return <Typography variant="body2" color="textSecondary">–</Typography>;
    const shown = all ? entries : entries.slice(0, SHOWN);
    return (
        <Box sx={{ display: "grid", gridTemplateColumns: "80px minmax(0, 1fr)", alignItems: "baseline", columnGap: 1.5, rowGap: 0.25, fontSize: "0.8125rem", lineHeight: 1.5, maxWidth: 520 }}>
            {shown.map(([key, value]) => {
                const text = value === null || value === undefined ? "–" : typeof value === "string" ? value : JSON.stringify(value);
                return (
                    <Box component="span" key={key} sx={{ display: "contents" }}>
                        <Box component="span" sx={{ color: "text.secondary", fontSize: "0.75rem", lineHeight: "1.25rem", overflow: "hidden", textOverflow: "ellipsis" }}>{key}</Box>
                        <Box component="span" title={text.length > LONG ? text : undefined} sx={{ fontFamily: MONO, fontSize: "0.75rem", lineHeight: "1.25rem", color: "#3d4656", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{text}</Box>
                    </Box>
                );
            })}
            {entries.length > SHOWN && (
                <Link component="button" type="button" onClick={() => setAll(!all)} sx={{ fontSize: "0.75rem", gridColumn: "2", justifySelf: "start" }}>
                    {all ? "Show less" : `${entries.length - SHOWN} more`}
                </Link>
            )}
        </Box>
    );
}

/** A label above its value, as in a summary of a document. */
export function Fact({ label, children }: { label: string; children: ReactNode }) {
    return (
        <Box sx={{ minWidth: 0 }}>
            <Typography variant="overline" component="div" sx={{ mb: 0.5 }}>{label}</Typography>
            <Box sx={{ typography: "body2", fontWeight: 500 }}>{children}</Box>
        </Box>
    );
}
