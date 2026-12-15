import { useEffect, useRef, useState } from "react";
import { Box, ButtonBase, CircularProgress, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { BBox, Page } from "../api/types";

export interface Highlight { boxes: BBox[]; color: string; label?: string; active?: boolean }

/** One box per line instead of one per word: joins neighbours that overlap vertically. */
function joinWords(boxes: BBox[]): BBox[] {
    const lines: BBox[] = [];
    for (const b of boxes) {
        const last = lines.at(-1);
        const overlap = last ? Math.min(last.y1, b.y1) - Math.max(last.y0, b.y0) : 0;
        const gap = last ? b.x0 - last.x1 : 0;
        if (last && overlap > 0.5 * Math.min(last.y1 - last.y0, b.y1 - b.y0) && gap > -0.01 && gap < 0.03) {
            lines[lines.length - 1] = {
                x0: Math.min(last.x0, b.x0), y0: Math.min(last.y0, b.y0), x1: Math.max(last.x1, b.x1), y1: Math.max(last.y1, b.y1),
            };
        } else lines.push(b);
    }
    return lines;
}

// One object URL per image, however many components show it.
const urls = new Map<Blob, { url: string; users: number }>();

/**
 * A stored page image. It is fetched with the user's token (an <img src> cannot carry it) and
 * shown via an object URL. Both are dropped when nothing shows the image any more.
 */
function usePageImage(documentId: string, page: number): { url: string | null; failed: boolean } {
    const image = useQuery({
        queryKey: ["page-image", documentId, page], queryFn: () => api.blob(`/documents/${documentId}/pages/${page}/image`),
        staleTime: Infinity, gcTime: 0, retry: false,
    });
    const blob = image.data;
    const [shown, setShown] = useState<{ blob: Blob; url: string } | null>(null);
    useEffect(() => {
        if (!blob) return;
        const entry = urls.get(blob) ?? { url: URL.createObjectURL(blob), users: 0 };
        entry.users += 1;
        urls.set(blob, entry);
        setShown({ blob, url: entry.url });
        return () => {
            setShown(null);
            entry.users -= 1;
            if (entry.users === 0) {
                urls.delete(blob);
                URL.revokeObjectURL(entry.url);
            }
        };
    }, [blob]);
    // Not the previous image, whose URL is about to end.
    return { url: blob && shown?.blob === blob ? shown.url : null, failed: image.isError };
}

/** Boxes are page-relative (0..1), so they scale with the image. */
function Marks({ highlights }: { highlights: Highlight[] }) {
    return highlights.flatMap((h, i) => joinWords(h.boxes).map((b, j) => (
        <Box
            key={`${i}-${j}`}
            title={h.label} data-active={h.active || undefined}
            sx={{
                position: "absolute",
                left: `${b.x0 * 100}%`, top: `${b.y0 * 100}%`,
                width: `${(b.x1 - b.x0) * 100}%`, height: `${(b.y1 - b.y0) * 100}%`,
                // Drawn outside the box, which ends exactly where the letters do.
                outline: `${h.active ? 2 : 1}px solid ${h.color}`, outlineOffset: "2px", bgcolor: h.active ? `${h.color}33` : `${h.color}14`,
                pointerEvents: "none", transition: "all .15s",
                scrollMargin: "88px", // clear of the header and the button that leads back
            }}
        />
    )));
}

/**
 * A whole page with the places of the fields marked. Each new `reveal` object scrolls to the active
 * field's mark, as soon as the image has its size: the page can be taller than the window.
 */
export function PageViewer({ documentId, page, highlights, reveal }: { documentId: string; page: number; highlights: Highlight[]; reveal?: object | null }) {
    const { url, failed } = usePageImage(documentId, page);
    const frame = useRef<HTMLDivElement>(null);
    const [loaded, setLoaded] = useState<string | null>(null);
    useEffect(() => {
        if (reveal && url && loaded === url) frame.current?.querySelector("[data-active]")?.scrollIntoView({ block: "nearest" });
    }, [reveal, url, loaded]);
    if (failed) return <Typography color="text.secondary">No page image available.</Typography>;
    if (!url) return <Box sx={{ p: 4, textAlign: "center" }}><CircularProgress size={24} /></Box>;
    return (
        <Box ref={frame} sx={{ position: "relative", width: "100%", lineHeight: 0, border: 1, borderColor: "divider", bgcolor: "white" }}>
            <img src={url} alt={`Page ${page}`} onLoad={() => setLoaded(url)} style={{ width: "100%", height: "auto" }} />
            <Marks highlights={highlights} />
        </Box>
    );
}

/** The part of a page around some boxes: half the page's width, or more if the boxes are wider. */
export function cutout(boxes: BBox[]): { x: number; y: number; width: number; height: number } {
    const left = Math.min(...boxes.map((b) => b.x0)), right = Math.max(...boxes.map((b) => b.x1));
    const top = Math.min(...boxes.map((b) => b.y0)), bottom = Math.max(...boxes.map((b) => b.y1));
    const fit = (start: number, size: number) => Math.min(Math.max(start, 0), 1 - size);
    const width = Math.min(1, Math.max(0.5, right - left + 0.06));
    // About two lines above and below. A value that fills the page is cut off, so that its buttons stay in view.
    const height = Math.min(0.3, bottom - top + 0.08);
    return { x: fit((left + right - width) / 2, width), y: fit(top - 0.04, height), width, height };
}

/** Wider than this, the text is large enough, and the cut-out would push the buttons away. */
export const CUTOUT_WIDTH = 480;

/** An enlarged cut-out of the page around one field. A tap opens the whole page. */
export function PageCutout({ documentId, page, highlight, onOpen }: { documentId: string; page: Page; highlight: Highlight; onOpen: () => void }) {
    const { url, failed } = usePageImage(documentId, page.page_number);
    if (failed || !page.width || !page.height) return <Typography variant="body2" color="text.secondary">No page image available.</Typography>;
    const part = cutout(highlight.boxes);
    return (
        // The border is on the outside: inside, it would count towards the proportions.
        <Box sx={{ border: 1, borderColor: "divider", bgcolor: "white", maxWidth: CUTOUT_WIDTH }}>
            <ButtonBase
                onClick={onOpen} aria-label={`show ${highlight.label} on page ${page.page_number}`}
                sx={{
                    display: "block", position: "relative", overflow: "hidden", width: "100%",
                    aspectRatio: `${part.width * page.width} / ${part.height * page.height}`,
                }}
            >
                <Box sx={{
                    position: "absolute", lineHeight: 0, width: `${100 / part.width}%`, height: `${100 / part.height}%`,
                    left: `${(-100 * part.x) / part.width}%`, top: `${(-100 * part.y) / part.height}%`,
                }}>
                    {url && <img src={url} alt="" style={{ width: "100%", height: "100%" }} />}
                    <Marks highlights={[highlight]} />
                </Box>
            </ButtonBase>
        </Box>
    );
}
