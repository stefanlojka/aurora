import { Alert, Box, Chip, CircularProgress, LinearProgress, Link, Tooltip, Typography, useMediaQuery, type ChipProps, type Theme } from "@mui/material";
import { Component, useEffect, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { errorMessage } from "../api/client";
import type { DocumentStatus, Field, Reason, Routing } from "../api/types";

const STATUS_COLOR: Record<DocumentStatus, ChipProps["color"]> = {
    RECEIVED: "default",
    QUEUED: "default",
    OCR_RUNNING: "info",
    OCR_COMPLETED: "info",
    INFERENCE_RUNNING: "info",
    IN_REVIEW: "warning",
    APPROVED: "success",
    REJECTED: "default",
    FAILED: "error",
};

export const PROCESSING: DocumentStatus[] = ["RECEIVED", "QUEUED", "OCR_RUNNING", "OCR_COMPLETED", "INFERENCE_RUNNING"];

export function StatusChip({ status }: { status: DocumentStatus }) {
    return (
        <Chip
            size="small"
            label={status.replace("_", " ").toLowerCase()}
            color={STATUS_COLOR[status]}
            variant={PROCESSING.includes(status) ? "outlined" : "filled"}
            data-testid="status-chip"
        />
    );
}

export function Confidence({ value, threshold }: { value: number | null; threshold?: number | null }) {
    if (value === null || value === undefined) return <Typography variant="body2" color="text.secondary">–</Typography>;
    const below = threshold !== undefined && threshold !== null && value < threshold;
    return (
        <Tooltip title={threshold ? `threshold ${threshold.toFixed(3)}` : ""}>
            <Box sx={{ minWidth: 90 }}>
                <Typography variant="body2" color={below ? "warning.main" : "text.primary"} sx={{ fontWeight: below ? 600 : 400 }}>
                    {(value * 100).toFixed(1)}%
                </Typography>
                <LinearProgress aria-hidden variant="determinate" value={value * 100} color={below ? "warning" : "primary"} sx={{ height: 4, borderRadius: 2 }} />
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
        ? `Known supplier: confirmed on ${routing.known_supplier_invoices} earlier invoices with this IBAN`
        : routing?.vendor_settled_by_letterhead && "No label names the vendor: this name stands at the top of the page";
    return why ? <Typography variant="caption" color="text.secondary" component="div">{why}</Typography> : null;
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

export function PageTitle({ title, tabTitle, subtitle, actions }: { title: string; tabTitle?: string; subtitle?: ReactNode; actions?: ReactNode }) {
    useTabTitle(tabTitle ?? title);
    return (
        <Box sx={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", mb: 2, gap: 2, flexWrap: "wrap" }}>
            <Box sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <Typography variant="h5" component="h1">{title}</Typography>
                {subtitle && <Typography variant="body2" color="text.secondary">{subtitle}</Typography>}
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
export function DocumentCell({ to, filename, details }: { to: string; filename: string; details: ReactNode[] }) {
    const wide = useWide();
    if (wide) return <Link component={RouterLink} to={to}>{filename}</Link>;
    return (
        <Box sx={{ overflowWrap: "anywhere" }}>
            <Link component={RouterLink} to={to} sx={{ display: "inline-block", py: 0.5 }}>{filename}</Link>
            <Typography variant="caption" color="text.secondary" sx={{ display: "block" }}>
                {details.map((d, i) => <span key={i}>{i > 0 && " · "}{d}</span>)}
            </Typography>
        </Box>
    );
}

export function formatDate(iso: string | null | undefined): string {
    return iso ? new Date(iso).toLocaleString() : "–";
}

export function formatBytes(n: number): string {
    return n < 1024 * 1024 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}
