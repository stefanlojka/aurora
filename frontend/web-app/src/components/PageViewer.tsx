import { useEffect, useState } from "react";
import { Box, CircularProgress, Typography } from "@mui/material";
import { api } from "../api/client";
import type { BBox } from "../api/types";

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

/**
 * Renders a stored page image with field bounding boxes on top. Boxes are page-
 * relative (0..1) so they scale with the image. The image is fetched with the
 * user's token (an <img src> cannot carry it) and shown via an object URL.
 */
export function PageViewer({ documentId, page, highlights }: { documentId: string; page: number; highlights: Highlight[] }) {
    const [url, setUrl] = useState<string | null>(null);
    const [error, setError] = useState(false);

    useEffect(() => {
        let revoked = false;
        let objectUrl: string | null = null;
        setUrl(null);
        setError(false);
        api.blob(`/documents/${documentId}/pages/${page}/image`)
            .then((blob) => {
                if (revoked) return;
                objectUrl = URL.createObjectURL(blob);
                setUrl(objectUrl);
            })
            .catch(() => { if (!revoked) setError(true); });
        return () => {
            revoked = true;
            if (objectUrl) URL.revokeObjectURL(objectUrl);
        };
    }, [documentId, page]);

    if (error) return <Typography color="text.secondary">No page image available.</Typography>;
    if (!url) return <Box sx={{ p: 4, textAlign: "center" }}><CircularProgress size={24} /></Box>;
    return (
        <Box sx={{ position: "relative", width: "100%", lineHeight: 0, border: 1, borderColor: "divider", bgcolor: "white" }}>
            <img src={url} alt={`Page ${page}`} style={{ width: "100%", height: "auto" }} />
            {highlights.flatMap((h, i) => joinWords(h.boxes).map((b, j) => (
                <Box
                    key={`${i}-${j}`}
                    title={h.label}
                    sx={{
                        position: "absolute",
                        left: `${b.x0 * 100}%`, top: `${b.y0 * 100}%`,
                        width: `${(b.x1 - b.x0) * 100}%`, height: `${(b.y1 - b.y0) * 100}%`,
                        // Drawn outside the box, which ends exactly where the letters do.
                        outline: `${h.active ? 2 : 1}px solid ${h.color}`, outlineOffset: "2px", bgcolor: h.active ? `${h.color}33` : `${h.color}14`,
                        pointerEvents: "none", transition: "all .15s",
                    }}
                />
            )))}
        </Box>
    );
}
