import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Alert, Box, Button, CircularProgress, Divider, Paper, TextField, Typography } from "@mui/material";
import { useAuth } from "../auth/AuthContext";
import { goToCompanySignIn, useSignInOptions } from "../auth/companySignIn";
import { errorMessage } from "../api/client";
import { useTabTitle } from "../components/common";

export function SignInFrame({ children }: { children: ReactNode }) {
    return (
        <Box component="main" sx={{ display: "grid", placeItems: "center", minHeight: "100vh", bgcolor: "background.default" }}>
            <Paper sx={{ p: 4, width: 380, maxWidth: "calc(100vw - 32px)", display: "flex", flexDirection: "column", gap: 2 }}>
                <Box>
                    <Typography variant="h5" component="h1" sx={{ letterSpacing: 3 }}>AURORA</Typography>
                    <Typography variant="body2" color="text.secondary">Document processing and decision support</Typography>
                </Box>
                {children}
            </Paper>
        </Box>
    );
}

function PasswordForm({ focus }: { focus: boolean }) {
    const { login } = useAuth();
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
        <Box component="form" onSubmit={submit} sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <TextField label="Email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus={focus} />
            <TextField label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            {error && <Alert severity="error">{error}</Alert>}
            <Button type="submit" variant="contained" disabled={busy}>Sign in</Button>
            <Typography variant="caption" color="text.secondary">
                Demo accounts are listed in the README. All documents are synthetic.
            </Typography>
        </Box>
    );
}

function CompanyButton() {
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    // "Back" on the company's page can bring this one back as it was left.
    useEffect(() => {
        const ready = () => setBusy(false);
        window.addEventListener("pageshow", ready);
        return () => window.removeEventListener("pageshow", ready);
    }, []);
    function go() {
        setBusy(true);
        setError(null);
        goToCompanySignIn().catch((err) => { setError(errorMessage(err)); setBusy(false); });
    }
    return (
        <>
            <Button variant="contained" size="large" disabled={busy} onClick={go}>Sign in with company account</Button>
            {error && <Alert severity="error">{error}</Alert>}
        </>
    );
}

export function LoginPage() {
    useTabTitle("Sign in");
    const { notice } = useAuth();
    const options = useSignInOptions();
    const [asAdmin, setAsAdmin] = useState(false);
    if (options.isPending) return <SignInFrame><CircularProgress aria-label="loading the page" sx={{ mx: "auto" }} /></SignInFrame>;
    // When the API can't say, the form at least shows what is wrong.
    const { password, company } = options.data ?? { password: "all", company: false };
    return (
        <SignInFrame>
            {notice && <Alert severity="warning">{notice}</Alert>}
            {company && <CompanyButton />}
            {company && password === "all" && (
                <>
                    <Divider>or</Divider>
                    <Typography variant="body2" color="text.secondary">
                        With your AURORA password, until you use your company account for the first time:
                    </Typography>
                </>
            )}
            {password === "admins" && !asAdmin
                ? <Button size="small" onClick={() => setAsAdmin(true)}>Use an administrator's password</Button>
                : password !== "none" && <PasswordForm focus={!company || asAdmin} />}
        </SignInFrame>
    );
}
