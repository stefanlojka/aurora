import { Alert, Box, Button, CircularProgress } from "@mui/material";
import { Route, Routes } from "react-router";
import { errorMessage } from "./api/client";
import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { DocumentDetailPage } from "./pages/DocumentDetailPage";
import { ReviewQueuePage } from "./pages/ReviewQueuePage";
import { ReviewWorkspacePage } from "./pages/ReviewWorkspacePage";
import { ModelsPage } from "./pages/ModelsPage";
import { AdminPage } from "./pages/AdminPage";
import { NotFoundPage, Require } from "./pages/MessagePages";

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
    if (!me) return <LoginPage />;
    return (
        <Routes>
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
