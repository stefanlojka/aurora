import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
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

createRoot(document.getElementById("root")!).render(
    <StrictMode>
        <QueryClientProvider client={queryClient}>
            <ThemeProvider theme={theme}>
                <CssBaseline />
                <ErrorBoundary fallback={<PageFailed />}>
                    <BrowserRouter>
                        <AuthProvider>
                            <App />
                        </AuthProvider>
                    </BrowserRouter>
                </ErrorBoundary>
            </ThemeProvider>
        </QueryClientProvider>
    </StrictMode>,
);
