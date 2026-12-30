import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode, type Ref } from "react";
import { Box, Button, GlobalStyles, Typography } from "@mui/material";
import { useLocation, useNavigate } from "react-router";
import { useWide } from "../src/components/common";
import { guidedInvoice } from "./install";

const VALID_IBAN = "SE45 5000 0000 0583 9825 7466";

const TOP_BAR = 72; // the app's own bar on a phone, and some room

interface Step { title: string; text: ReactNode; /** What to look at: outlined, and scrolled to. */ target?: string }

const LOOK: Step = {
    title: "AURORA needs your help with one value",
    text: "It read this invoice and filled in the fields. The IBAN fails its checksum, so it can't be right, and AURORA doesn't let the invoice through on its own.",
    target: '[data-testid="field-iban"]',
};
/** On a narrow screen the buttons have words, beside the page they are icons. */
const correct = (icons: boolean): Step => ({
    title: "Correct the IBAN",
    text: <>Say the supplier has given you the right one: <Box component="code" sx={{ userSelect: "all", whiteSpace: "nowrap" }}>{VALID_IBAN}</Box>. {icons ? "Click the pencil at the IBAN" : <>Tap <b>Correct</b> below the IBAN</>}, enter it and save.</>,
    target: '[data-testid="field-iban"]',
});
const APPROVE: Step = {
    title: "Approve the invoice",
    text: "Every flagged value has a decision now. Your approval checks all values once more.",
    target: '[data-testid="approve"]',
};
const DONE: Step = {
    title: "Done: the data can be passed on",
    text: <>See what another system receives. Who decided what stays on record under <b>History &amp; audit</b>.</>,
};

/** Leads through one invoice, from the flagged value to the approval. It follows what the visitor does. */
export function Guide({ onResults, onEnd }: { onResults: () => void; onEnd: () => void }) {
    const navigate = useNavigate();
    const { pathname } = useLocation();
    const { id, status, touched, settled } = useSyncExternalStore(guidedInvoice.subscribe, guidedInvoice.get);
    const [looked, setLooked] = useState(false);
    const icons = useWide("lg");
    const bar = useRef<HTMLDivElement>(null);

    const at = status === "APPROVED" ? 3 : settled ? 2 : looked || touched ? 1 : 0;
    const step = [LOOK, correct(icons), APPROVE, DONE][at];
    const away = at < 3 && pathname !== `/review/${id}`;
    const target = away ? undefined : step.target;

    useEffect(() => {
        if (!target) return;
        // The page may still be loading.
        const timer = setInterval(() => {
            const found = document.querySelector(target);
            if (!found) return;
            clearInterval(timer);
            // Into the middle of what the tour leaves free. If it is taller, its lower end with the buttons.
            const free = { top: TOP_BAR, bottom: bar.current!.closest("aside")!.getBoundingClientRect().top - 12 };
            const { top, bottom } = found.getBoundingClientRect();
            const by = bottom - top > free.bottom - free.top ? bottom - free.bottom : (top + bottom - free.top - free.bottom) / 2;
            scrollBy({ top: by, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        }, 100);
        return () => clearInterval(timer);
    }, [target, at]);

    if (status === "REJECTED") {
        return <Shown title="You rejected the invoice" text="That is a decision too: nothing is passed on. Start over to try the other way."><Button size="small" variant="contained" onClick={onEnd}>End the tour</Button></Shown>;
    }
    return (
        <>
            {target && <GlobalStyles styles={{ [target]: { outline: "3px solid #3451b2 !important", outlineOffset: "3px" } }} />}
            <Shown ref={bar} count={`Step ${at + 1} of 4`} title={step.title} text={step.text}>
                {at < 3 && <Button size="small" onClick={onEnd}>End the tour</Button>}
                {away && <Button size="small" variant="contained" onClick={() => navigate(`/review/${id}`)}>Back to the invoice</Button>}
                {!away && at === 0 && <Button size="small" variant="contained" onClick={() => setLooked(true)}>Next</Button>}
                {at === 3 && <>
                    <Button size="small" onClick={onEnd}>Finish</Button>
                    <Button size="small" variant="contained" onClick={onResults}>Show what is passed on</Button>
                </>}
            </Shown>
        </>
    );
}

function Shown({ ref, count, title, text, children }: { ref?: Ref<HTMLDivElement>; count?: string; title: string; text: ReactNode; children: ReactNode }) {
    return (
        <Box ref={ref} component="section" aria-label="Tour" sx={{ flexBasis: "100%", display: "flex", flexWrap: { xs: "wrap", sm: "nowrap" }, alignItems: "center", gap: 1.5, pb: 1, mb: 0.5, borderBottom: 1, borderColor: "divider" }}>
            <Box aria-live="polite" sx={{ flexGrow: 1 }}>
                <Typography variant="body2" sx={{ fontWeight: 650 }}>
                    {count && <Box component="span" sx={{ color: "primary.main", mr: 1 }}>{count}</Box>}{title}
                </Typography>
                <Typography variant="body2" color="textSecondary">{text}</Typography>
            </Box>
            <Box sx={{ display: "flex", gap: 1, flexShrink: 0, ml: "auto" }}>{children}</Box>
        </Box>
    );
}
