import { alpha, createTheme, type Theme } from "@mui/material";

// The look of the whole app: one place for colours, type and the shape of the parts.

export const MONO = 'ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace';
const SANS = 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';

const INK = "#111827";
const MUTED = "#4f5967";
const LINE = "#e3e7ed";
const SOFT_LINE = "#e6e9ef";

/** The colours of the logo: the northern lights. */
export const AURORA_GRADIENT = "linear-gradient(135deg, #14b8a6 0%, #3b82f6 55%, #8b5cf6 100%)";

type Tone = "primary" | "secondary" | "error" | "warning" | "info" | "success";
const tone = (theme: Theme, color: unknown) => theme.palette[color as Tone];

export const theme = createTheme({
    palette: {
        primary: { main: "#3451b2", dark: "#273f8f", light: "#e9edfb", contrastText: "#fff" },
        secondary: { main: "#0f766e" },
        success: { main: "#16a34a", dark: "#166534" },
        warning: { main: "#d97706", dark: "#92400e" },
        error: { main: "#dc2626", dark: "#991b1b" },
        info: { main: "#0284c7", dark: "#075985" },
        text: { primary: INK, secondary: MUTED },
        divider: LINE,
        background: { default: "#f4f5f8", paper: "#fff" },
        action: { hover: "rgba(52, 81, 178, 0.05)", selected: "rgba(52, 81, 178, 0.09)" },
    },
    shape: { borderRadius: 8 },
    typography: {
        fontFamily: SANS,
        h4: { fontSize: "1.875rem", fontWeight: 700, letterSpacing: "-0.02em", lineHeight: 1.2 },
        h5: { fontSize: "1.75rem", fontWeight: 650, letterSpacing: "-0.015em", lineHeight: 1.3 },
        h6: { fontSize: "1.0625rem", fontWeight: 600, letterSpacing: "-0.005em" },
        subtitle1: { fontSize: "1.0625rem", fontWeight: 650, lineHeight: 1.5 },
        subtitle2: { fontSize: "0.875rem", fontWeight: 600 },
        body2: { lineHeight: 1.5 },
        button: { textTransform: "none", fontWeight: 600, letterSpacing: 0 },
        overline: { fontSize: "0.6875rem", fontWeight: 600, letterSpacing: "0.08em", lineHeight: 1.6, color: MUTED },
        caption: { fontSize: "0.8125rem", lineHeight: 1.5 },
    },
    components: {
        MuiCssBaseline: {
            styleOverrides: {
                body: {
                    fontVariantNumeric: "tabular-nums",
                    WebkitFontSmoothing: "antialiased", MozOsxFontSmoothing: "grayscale",
                    // A faint tint at the top, as on the sign-in page.
                    backgroundImage: "linear-gradient(180deg, #eceef4 0, rgba(244, 245, 248, 0) 240px)", backgroundRepeat: "no-repeat",
                },
                "code, kbd, samp, pre": { fontFamily: MONO, fontSize: "0.9em" },
                "table": { fontVariantNumeric: "tabular-nums" },
            },
        },
        MuiPaper: {
            defaultProps: { variant: "outlined" },
            styleOverrides: {
                outlined: { borderColor: "#e0e3eb", borderRadius: 12, boxShadow: "0 1px 2px rgba(16, 24, 40, 0.04)" },
            },
        },
        MuiAppBar: {
            defaultProps: { elevation: 0, color: "inherit" },
            styleOverrides: {
                root: { backgroundColor: "rgba(255, 255, 255, 0.92)", backdropFilter: "blur(8px)", color: INK, borderBottom: `1px solid ${LINE}`, borderRadius: 0, boxShadow: "none" },
            },
        },
        MuiDrawer: {
            styleOverrides: { paper: { backgroundColor: "#141a2e", backgroundImage: "linear-gradient(180deg, #19213a 0, #121727 100%)", color: "#fff", border: 0, borderRadius: 0, boxShadow: "none" } },
        },
        MuiDialog: {
            styleOverrides: {
                paper: { border: "none", borderRadius: 14, boxShadow: "0 24px 48px -12px rgba(16, 24, 40, 0.25)" },
            },
        },
        MuiBackdrop: {
            styleOverrides: { root: { variants: [{ props: { invisible: false }, style: { backgroundColor: "rgba(16, 24, 40, 0.56)" } }] } },
        },
        MuiDialogTitle: { styleOverrides: { root: { fontSize: "1.125rem", fontWeight: 650, letterSpacing: "-0.01em", padding: "20px 24px 8px" } } },
        MuiDialogActions: { styleOverrides: { root: { padding: "12px 24px 20px", gap: 4 } } },
        MuiButton: {
            defaultProps: { disableElevation: true },
            styleOverrides: {
                root: {
                    borderRadius: 8,
                    variants: [
                        { props: { variant: "outlined", color: "primary" }, style: { borderColor: "#d0d5dd", color: INK, backgroundColor: "#fff", "&:hover": { backgroundColor: "#f8fafc", borderColor: "#b9c0cc" } } },
                        { props: { variant: "contained" }, style: { boxShadow: "0 1px 2px rgba(16, 24, 40, 0.08)" } },
                    ],
                },
                sizeMedium: { padding: "7px 16px" },
            },
        },
        MuiIconButton: { styleOverrides: { root: { borderRadius: 8 } } },
        MuiChip: {
            styleOverrides: {
                root: ({ ownerState, theme }) => {
                    const color = ownerState.color && ownerState.color !== "default" ? tone(theme, ownerState.color) : null;
                    const outlined = ownerState.variant === "outlined";
                    return {
                        borderRadius: 6, fontWeight: 500, fontSize: "0.75rem", height: ownerState.size === "small" ? 22 : 28,
                        ...(color
                            ? {
                                color: color.dark, border: "1px solid transparent", backgroundColor: alpha(color.main, outlined ? 0.1 : 0.12),
                            }
                            : { color: "#344054", border: `1px solid ${LINE}`, backgroundColor: outlined ? "#fff" : "#f2f4f7" }),
                    };
                },
                label: { paddingLeft: 8, paddingRight: 8 },
            },
        },
        MuiTableCell: {
            styleOverrides: {
                root: { borderBottomColor: SOFT_LINE, "&:first-of-type": { paddingLeft: 20 }, "&:last-of-type": { paddingRight: 20 } },
                head: { fontSize: "0.75rem", fontWeight: 600, color: "#4a5366", backgroundColor: "#f7f8fb", borderBottomColor: LINE, whiteSpace: "nowrap", lineHeight: 1.4 },
                sizeSmall: { paddingTop: 11, paddingBottom: 11 },
            },
        },
        MuiTableRow: { styleOverrides: { root: { "&:last-child td": { borderBottom: 0 } } } },
        MuiTabs: {
            // Tabs that don't fit can be scrolled to instead of being cut off.
            defaultProps: { variant: "scrollable" },
            styleOverrides: { root: { minHeight: 44, borderBottom: `1px solid ${LINE}` }, indicator: { height: 2, borderRadius: 2 } },
        },
        MuiTab: { styleOverrides: { root: { minHeight: 44, fontSize: "0.875rem", paddingLeft: 4, paddingRight: 4, marginRight: 20, minWidth: 0, color: MUTED } } },
        MuiLink: { defaultProps: { underline: "hover" }, styleOverrides: { root: { fontWeight: 500 } } },
        MuiLinearProgress: {
            styleOverrides: { root: { borderRadius: 4, backgroundColor: "#dde1e8" }, bar: { borderRadius: 4 } },
        },
        MuiInputBase: {
            // 16 px on a phone, where smaller text makes the browser zoom in.
            styleOverrides: { root: ({ theme }) => ({ [theme.breakpoints.up("md")]: { fontSize: "0.875rem" } }) },
        },
        MuiInputLabel: {
            styleOverrides: { root: ({ theme }) => ({ [theme.breakpoints.up("md")]: { fontSize: "0.875rem", "&.MuiInputLabel-shrink": { fontSize: "1rem" } } }) },
        },
        MuiOutlinedInput: {
            styleOverrides: {
                root: { backgroundColor: "#fff", "&:hover .MuiOutlinedInput-notchedOutline": { borderColor: "#b9c0cc" } },
                notchedOutline: { borderColor: "#d0d5dd" },
            },
        },
        MuiAlert: {
            styleOverrides: {
                root: ({ ownerState, theme }) => {
                    const color = tone(theme, ownerState.severity ?? "success");
                    return { borderRadius: 10, border: `1px solid ${alpha(color.main, 0.25)}`, alignItems: "flex-start" };
                },
            },
        },
        MuiTooltip: { styleOverrides: { tooltip: { backgroundColor: INK, fontSize: "0.75rem", fontWeight: 500, borderRadius: 6, padding: "6px 10px" } } },
        MuiListItemButton: { styleOverrides: { root: { borderRadius: 8 } } },
        // The page controls of a list, small enough for a phone.
        MuiTablePagination: {
            styleOverrides: {
                toolbar: ({ theme }) => ({ [theme.breakpoints.down("md")]: { paddingLeft: 8 } }),
                selectLabel: ({ theme }) => ({ [theme.breakpoints.down("md")]: { display: "none" } }),
                select: ({ theme }) => ({ [theme.breakpoints.down("md")]: { minWidth: 24 } }),
            },
        },
    },
});
