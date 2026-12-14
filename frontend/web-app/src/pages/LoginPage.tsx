import { useState, type FormEvent } from "react";
import { Alert, Box, Button, Paper, TextField, Typography } from "@mui/material";
import { useAuth } from "../auth/AuthContext";
import { errorMessage } from "../api/client";
import { useTabTitle } from "../components/common";

export function LoginPage() {
    const { login } = useAuth();
    useTabTitle("Sign in");
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    async function submit(e: FormEvent) {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
            await login(email, password);
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(false);
        }
    }

    return (
        <Box sx={{ display: "grid", placeItems: "center", minHeight: "100vh", bgcolor: "background.default" }}>
            <Paper component="form" onSubmit={submit} sx={{ p: 4, width: 380, maxWidth: "calc(100vw - 32px)", display: "flex", flexDirection: "column", gap: 2 }}>
                <Box>
                    <Typography variant="h5" component="h1" sx={{ letterSpacing: 3 }}>AURORA</Typography>
                    <Typography variant="body2" color="text.secondary">Document processing and decision support</Typography>
                </Box>
                <TextField label="Email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
                <TextField label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
                {error && <Alert severity="error">{error}</Alert>}
                <Button type="submit" variant="contained" disabled={busy}>Sign in</Button>
                <Typography variant="caption" color="text.secondary">
                    Demo accounts are listed in the README. All documents are synthetic.
                </Typography>
            </Paper>
        </Box>
    );
}
