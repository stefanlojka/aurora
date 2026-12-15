import { Alert, Box, Chip, LinearProgress, Link, Tooltip, Typography, useMediaQuery, type ChipProps, type Theme } from "@mui/material";
import { useEffect, type ReactNode } from "react";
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

/** `explain` writes the explanations out: touch has no mouse for the tooltips. */
export function ReasonChips({ reasons, explain = false }: { reasons: Reason[]; explain?: boolean }) {
    return (
        <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap" }}>
            {reasons.map((r, i) => (
                <Tooltip key={i} title={r.message}>
                    <Chip size="small" variant="outlined" color={r.code.includes("error") || r.code.includes("missing") ? "error" : "warning"} label={r.code.replaceAll("_", " ")} />
                </Tooltip>
            ))}
            {explain && reasons.map((r, i) => <Typography key={i} variant="caption" sx={{ width: "100%" }}>{r.message}</Typography>)}
        </Box>
    );
}

/** Why a vendor without a label on the invoice isn't flagged. */
export function KnownSupplier({ field, routing }: { field: Field; routing?: Routing | null }) {
    if (field.name !== "vendor_name" || field.status === "corrected" || !routing?.known_supplier_invoices) return null;
    return <Typography variant="caption" color="text.secondary" component="div">Known supplier: confirmed on {routing.known_supplier_invoices} earlier invoices with this IBAN</Typography>;
}

export function ErrorAlert({ error }: { error: unknown }) {
    if (!error) return null;
    return <Alert severity="error" sx={{ my: 1 }}>{errorMessage(error)}</Alert>;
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
