import { useEffect, useRef, useState } from "react";
import { Alert, Button, CircularProgress, Typography } from "@mui/material";
import { Link as RouterLink, Navigate, useNavigate } from "react-router";
import { errorMessage } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { returnTo } from "../auth/companySignIn";
import { useTabTitle } from "../components/common";
import { SignInFrame } from "./LoginPage";

/** Where the company's sign-in page sends the browser back to, with a one-time code or an error. */
export function SignedInPage() {
    const { finishCompanySignIn } = useAuth();
    const navigate = useNavigate();
    useTabTitle("Sign in");
    const [answer] = useState(() => {
        const query = new URLSearchParams(location.search);
        const code = query.get("code");
        const state = query.get("state");
        return { proof: code && state ? { code, state } : null, refused: query.has("error") };
    });
    // The provider's own error text isn't shown: anybody can put a text into a link.
    const [error, setError] = useState<string | null>(answer.refused ? "The company's sign-in was cancelled or refused." : null);
    const sent = useRef(false);

    useEffect(() => {
        if (sent.current || !(answer.proof || answer.refused)) return; // the code works once
        sent.current = true;
        navigate("/signed-in", { replace: true }); // neither the code nor the error belongs in the browser's history
        if (answer.proof && !answer.refused) finishCompanySignIn(answer.proof).catch((err) => setError(errorMessage(err)));
    }, [answer, finishCompanySignIn, navigate]);

    if (error) {
        return (
            <SignInFrame>
                <Alert severity="error">{error}</Alert>
                <Button variant="contained" component={RouterLink} to={returnTo.get()}>Back to sign-in</Button>
            </SignInFrame>
        );
    }
    // Opened by hand, or loaded again.
    if (!answer.proof) return <Navigate to={returnTo.get()} replace />;
    return (
        <SignInFrame>
            <Typography sx={{ display: "flex", alignItems: "center", gap: 2 }}><CircularProgress size={24} aria-hidden /> Signing in…</Typography>
        </SignInFrame>
    );
}

/** Signed in: on to the page that was asked for. */
export function BackToWork() {
    const [to] = useState(returnTo.get);
    useEffect(() => returnTo.clear(), []);
    return <Navigate to={to} replace />;
}
