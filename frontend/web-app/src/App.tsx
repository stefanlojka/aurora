import { lazy, type ComponentType } from "react";
import { Alert, Box, Button, CircularProgress } from "@mui/material";
import { Route, Routes } from "react-router";
import { errorMessage } from "./api/client";
import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage, PageNotLoaded, Require } from "./pages/MessagePages";
import { BackToWork, SignedInPage } from "./pages/SignedInPage";

/** A page whose code is loaded when it is first opened. */
const page = (load: () => Promise<ComponentType>) => lazy(() => load().catch(() => PageNotLoaded).then((component) => ({ default: component })));

const OverviewPage = page(() => import("./pages/OverviewPage").then((m) => m.OverviewPage));
const DocumentsPage = page(() => import("./pages/DocumentsPage").then((m) => m.DocumentsPage));
const DocumentDetailPage = page(() => import("./pages/DocumentDetailPage").then((m) => m.DocumentDetailPage));
const ReviewQueuePage = page(() => import("./pages/ReviewQueuePage").then((m) => m.ReviewQueuePage));
const ReviewWorkspacePage = page(() => import("./pages/ReviewWorkspacePage").then((m) => m.ReviewWorkspacePage));
const ModelsPage = page(() => import("./pages/ModelsPage").then((m) => m.ModelsPage));
const AdminPage = page(() => import("./pages/AdminPage").then((m) => m.AdminPage));

export function App() {
    const { me, loading, error, retry, logout } = useAuth();
    if (loading) {
        return <Box sx={{ display: "grid", placeItems: "center", height: "100vh" }}><CircularProgress /></Box>;
    }
    if (!me && error) {
        return (
            <Box sx={{ display: "grid", placeItems: "center", height: "100vh" }}>
                <Alert severity="error" action={<><Button color="inherit" onClick={retry}>Try again</Button><Button color="inherit" onClick={logout}>Sign out</Button></>}>
                    AURORA can't be reached at the moment: {errorMessage(error)}
                </Alert>
            </Box>
        );
    }
    if (!me) {
        return (
            <Routes>
                <Route path="signed-in" element={<SignedInPage />} />
                <Route path="*" element={<LoginPage />} />
            </Routes>
        );
    }
    return (
        <Routes>
            <Route path="signed-in" element={<BackToWork />} />
            <Route element={<Layout />}>
                <Route index element={<OverviewPage />} />
                <Route path="documents" element={<DocumentsPage />} />
                <Route path="documents/:id" element={<DocumentDetailPage />} />
                <Route path="review" element={<Require permission="documents:review"><ReviewQueuePage /></Require>} />
                <Route path="review/:id" element={<Require permission="documents:review"><ReviewWorkspacePage /></Require>} />
                <Route path="models" element={<Require permission="models:read"><ModelsPage /></Require>} />
                <Route path="admin" element={<Require permission="audit:read"><AdminPage /></Require>} />
                <Route path="*" element={<NotFoundPage />} />
            </Route>
        </Routes>
    );
}
