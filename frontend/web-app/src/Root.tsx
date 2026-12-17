import { StrictMode, type ComponentType, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { CssBaseline, ThemeProvider, createTheme } from "@mui/material";
import { App } from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { ApiError } from "./api/client";
import { ErrorBoundary } from "./components/common";
import { PageFailed } from "./pages/MessagePages";

const queryClient = new QueryClient({
    defaultOptions: {
        queries: {
            staleTime: 5_000,
            retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
        },
    },
});

const theme = createTheme({
    palette: { primary: { main: "#1f3a5f" }, secondary: { main: "#4a7c59" }, background: { default: "#f6f7f9" } },
    shape: { borderRadius: 6 },
    components: {
        MuiPaper: { defaultProps: { variant: "outlined" } },
        // Tabs that don't fit can be scrolled to instead of being cut off.
        MuiTabs: { defaultProps: { variant: "scrollable" } },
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

/** The whole app. The demo (demo/) gives it another router and something to show beside it. */
export function Root({ Router, children }: { Router: ComponentType<{ children?: ReactNode }>; children?: ReactNode }) {
    return (
        <StrictMode>
            <QueryClientProvider client={queryClient}>
                <ThemeProvider theme={theme}>
                    <CssBaseline />
                    <ErrorBoundary fallback={<PageFailed />}>
                        <Router>
                            <AuthProvider>
                                <App />
                            </AuthProvider>
                            {children}
                        </Router>
                    </ErrorBoundary>
                </ThemeProvider>
            </QueryClientProvider>
        </StrictMode>
    );
}
