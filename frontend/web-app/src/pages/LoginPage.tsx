import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Alert, Box, Button, CircularProgress, Divider, Paper, TextField, Typography } from "@mui/material";
import { useAuth } from "../auth/AuthContext";
import { goToCompanySignIn, useSignInOptions } from "../auth/companySignIn";
import { errorMessage } from "../api/client";
import { useTabTitle } from "../components/common";

export function SignInFrame({ children }: { children: ReactNode }) {
    return (
        <Box component="main" sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", md: "minmax(0, 5fr) minmax(0, 7fr)" }, minHeight: "100vh", bgcolor: "background.default", backgroundImage: { md: "radial-gradient(ellipse at 70% 45%, rgba(52, 81, 178, 0.07), transparent 60%)" } }}>
            {/* On a wide screen, the same dark colour as the app's menu, with the name large. */}
            <Box aria-hidden sx={{
                display: { xs: "none", md: "flex" }, flexDirection: "column", justifyContent: "space-between", p: 6, color: "#fff",
                background: "radial-gradient(rgba(255, 255, 255, 0.07) 1px, transparent 1px) 0 0 / 22px 22px, radial-gradient(700px 420px at 0% 100%, rgba(99, 102, 241, 0.35), transparent 60%), linear-gradient(180deg, #19213a 0%, #121727 100%)",
            }}>
                <Typography sx={{ fontWeight: 700, letterSpacing: "0.12em", fontSize: "0.9375rem" }}>AURORA</Typography>
                <Box sx={{ mb: "16vh" }}>
                    <Typography sx={{ fontSize: "2.5rem", fontWeight: 700, lineHeight: 1.2, maxWidth: 360 }}>Documents in, checked data out.</Typography>
                    <Box sx={{ width: 40, height: 3, borderRadius: 2, bgcolor: "#a5b4ff", my: 2.5 }} />
                    <Typography sx={{ color: "rgba(255, 255, 255, 0.72)", maxWidth: 380 }}>Document processing and decision support</Typography>
                    <Box component="ul" sx={{ listStyle: "none", p: 0, mt: 3, mb: 0, display: "grid", gap: 1.25, color: "rgba(255, 255, 255, 0.82)", fontSize: "0.9375rem" }}>
                        {["Classifies each document and reads its fields", "Checks the values and explains every doubt", "Sends what it isn't sure of to a person"].map((t) => (
                            <Box component="li" key={t} sx={{ display: "flex", alignItems: "center", gap: 1.25, "&::before": { content: '""', width: 6, height: 6, borderRadius: "50%", bgcolor: "#a5b4ff", flexShrink: 0 } }}>{t}</Box>
                        ))}
                    </Box>
                </Box>
                <Typography variant="caption" sx={{ color: "rgba(255, 255, 255, 0.5)" }}>Synthetic demo data only.</Typography>
            </Box>
            <Box sx={{ display: "grid", placeItems: "center", px: 2, py: 4 }}>
                <Paper sx={{ p: { xs: 3, sm: 4 }, width: 480, maxWidth: "calc(100vw - 32px)", display: "flex", flexDirection: "column", gap: 2.5, boxShadow: "0 12px 32px -12px rgba(16, 24, 40, 0.18)" }}>
                    <Box sx={{ mb: 0.5 }}>
                        <Typography component="h1" sx={{ fontSize: "1.25rem", fontWeight: 600 }}>Sign in</Typography>
                        <Typography variant="body2" color="textSecondary" sx={{ mt: 0.5 }}>to AURORA</Typography>
                    </Box>
                    {children}
                </Paper>
            </Box>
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
            <Button type="submit" variant="contained" size="large" disabled={busy}>Sign in</Button>
            <Typography variant="body2" color="textSecondary" sx={{ textAlign: "center", fontSize: "0.8125rem" }}>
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
                    <Typography variant="body2" color="textSecondary">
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
