import { useState, useSyncExternalStore } from "react";
import { Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Link, Paper, Typography } from "@mui/material";
import { useNavigate } from "react-router";
import { Guide } from "./Guide";
import { approvedResults, guidedInvoice, languageModel, recordedOn } from "./install";

const SOURCE = "https://github.com/stefanlojka/aurora";
const MENU = 232; // the width of the app's menu

/** Says what the demo is, and shows what another system would receive. */
export function DemoBar() {
    const navigate = useNavigate();
    const [open, setOpen] = useState<"about" | "results" | null>("about");
    const results = useSyncExternalStore(approvedResults.subscribe, approvedResults.get);
    const [touring, setTouring] = useState(false);
    const close = () => setOpen(null);
    const tour = () => { close(); setTouring(true); navigate(`/review/${guidedInvoice.get().id}`); };
    return (
        <>
            <Paper square component="aside" aria-label="Demo" sx={{
                position: touring ? "sticky" : { md: "sticky" }, bottom: 0, mt: "auto", ml: { md: `${MENU}px` }, px: { xs: 2, md: 3 }, py: 1, zIndex: 1, bgcolor: "#fff",
                border: 0, borderTop: 1, borderColor: "divider", boxShadow: "0 -8px 20px -8px rgba(16, 24, 40, 0.18)",
                display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1, overflow: "visible",
                "&::before": { content: '""', position: "absolute", left: 0, right: 0, top: -33, height: 32, pointerEvents: "none", background: "linear-gradient(180deg, rgba(244, 245, 248, 0), rgba(244, 245, 248, 0.92))" },
            }}>
                {touring && <Guide onResults={() => setOpen("results")} onEnd={() => setTouring(false)} />}
                <Typography variant="body2" color="textSecondary" sx={{ flexGrow: 1, display: { xs: touring ? "none" : "flex", md: "flex" }, alignItems: "center", gap: 1, flexWrap: "wrap" }}>
                    <Box component="b" sx={{ px: 1, py: 0.25, borderRadius: 1, bgcolor: "#fef3c7", color: "#92400e", fontSize: "0.75rem", fontWeight: 600 }}>Demo</Box>
                    <span>Recorded results of thirteen made-up documents. What you enter stays in this tab.</span>
                </Typography>
                <Button size="small" onClick={() => setOpen("results")}>Approved results ({results.items.length})</Button>
                <Button size="small" onClick={() => setOpen("about")}>About</Button>
                <Button size="small" onClick={() => location.reload()}>Start over</Button>
            </Paper>
            <Dialog open={open === "about"} onClose={close} maxWidth="sm">
                <DialogTitle>AURORA: documents in, checked data out</DialogTitle>
                <DialogContent>
                    <Typography variant="body2" gutterBottom>
                        AURORA reads documents, recognises their type, extracts the values and checks them. What it isn't sure of goes to a person: here, that is you. <b>The tour takes a minute</b> and follows one invoice with a wrong IBAN until it is approved. More to try:
                    </Typography>
                    <Typography variant="body2" component="ul" sx={{ pl: 3, "& li": { mb: 0.75 } }}>
                        <li>Open <b>invoice-poor-scan.png</b>, a crooked and blurred scan. AURORA can't make out the supplier's name, so it asks you.{languageModel && " A suggestion doesn't replace a look at the page here."}</li>
                        <li>Open <b>receipt-bakery-scan.png</b>, which AURORA takes for an invoice. Change its type to Receipt: the fields are filled in again, some of them with a warning. <b>receipt-swedish-scan.png</b> works the same way.</li>
                        {languageModel && <li>Open <b>medical-form-scan.png</b>, whose layout AURORA doesn't know, and click <b>Suggest type and values</b>. A language model suggests them, and you decide about each.</li>}
                    </Typography>
                    {languageModel && (
                        <Typography variant="body2" sx={{ mt: 1.5, px: 1.5, py: 1, borderRadius: 1.5, bgcolor: "#f3eefc" }}>
                            <b>You choose the language model:</b> a local one, one from a provider, or none. Claude from Anthropic was used only to record this demo.
                        </Typography>
                    )}
                    <Box sx={{ mt: 1.5, pt: 1.5, borderTop: 1, borderColor: "divider", "& p": { fontSize: "0.8125rem", color: "#475569" } }}>
                        <Typography variant="body2" color="textSecondary">
                            The documents are synthetic. AURORA processed them on {recordedOn}; this page replays that recording and needs no server.
                            So it can't take your own documents, and its search is simpler.
                            {languageModel && <> The suggestions are recorded too, and nothing is sent to a language model.</>}
                        </Typography>
                        <Typography variant="body2" color="textSecondary" sx={{ mt: 1 }}>
                            The sign-in, the workers, the database and the monitoring aren't shown.
                            The full system runs with Docker Compose: <Link href={SOURCE} target="_blank" rel="noopener">source and documentation</Link>.
                        </Typography>
                    </Box>
                </DialogContent>
                <DialogActions>
                    <Button onClick={close}>Look around</Button>
                    <Button onClick={() => { close(); navigate("/review"); }}>Open the review queue</Button>
                    <Button variant="contained" onClick={tour}>Take the tour</Button>
                </DialogActions>
            </Dialog>
            <Dialog open={open === "results"} onClose={close} maxWidth="md" fullWidth>
                <DialogTitle>What another system receives</DialogTitle>
                <DialogContent>
                    <Typography variant="body2" gutterBottom>
                        {results.items.length
                            ? <>The answer to <code>GET /api/v1/integration/v1/results</code>. Only approved documents are in it.</>
                            : "Nothing yet: only approved documents are passed on. Approve one first."}
                    </Typography>
                    {results.items.length > 0 && (
                        <Box component="pre" data-testid="approved-results" sx={{ fontSize: 12, bgcolor: "#f8fafc", border: 1, borderColor: "divider", borderRadius: 2, p: 2, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(results, null, 2)}</Box>
                    )}
                </DialogContent>
                <DialogActions><Button onClick={close}>Close</Button></DialogActions>
            </Dialog>
        </>
    );
}
