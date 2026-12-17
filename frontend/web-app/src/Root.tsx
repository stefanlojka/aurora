import { StrictMode, type ComponentType, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { CssBaseline, ThemeProvider } from "@mui/material";
import { App } from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { ApiError } from "./api/client";
import { ErrorBoundary } from "./components/common";
import { PageFailed } from "./pages/MessagePages";
import { theme } from "./theme";

const queryClient = new QueryClient({
    defaultOptions: {
        queries: {
            staleTime: 5_000,
            retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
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
