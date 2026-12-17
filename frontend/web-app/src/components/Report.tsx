import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Children, type ReactNode } from "react";
import { Box } from "@mui/material";
import { MONO } from "../theme";

/** A list item that starts with "Label:" stands as a label column and a value column. */
function Item({ children }: { children?: ReactNode }) {
    const parts = Children.toArray(children);
    const match = typeof parts[0] === "string" ? /^([^:]{1,32}):\s*(.*)$/s.exec(parts[0]) : null;
    if (!match) return <li>{children}</li>;
    return (
        <Box component="li" sx={{ display: "grid", gridTemplateColumns: "136px minmax(0, 1fr)" }}>
            <Box component="span" sx={{ color: "text.secondary" }}>{match[1]}</Box>
            <Box component="span" sx={{ overflowWrap: "anywhere" }}>{match[2]}{parts.slice(1)}</Box>
        </Box>
    );
}

/** A model's evaluation report, in the type and tables of the app. Its own title repeats the dialog's, so it is left out. */
export default function Report({ markdown }: { markdown: string }) {
    return (
        <Box sx={{
            typography: "body2", color: "text.primary",
            "& > h1:first-of-type": { display: "none" },
            "& h1": { fontSize: "1.125rem", fontWeight: 650, mt: 3, mb: 1 },
            "& h2": { fontSize: "1rem", fontWeight: 650, mt: 3, mb: 1 },
            "& h3": { fontSize: "0.875rem", fontWeight: 650, mt: 2, mb: 0.75 },
            "& p, & ul, & ol": { my: 1, lineHeight: 1.6 },
            "& ol": { pl: 2.5 },
            "& ul": { listStyle: "none", pl: 0, borderTop: 1, borderColor: "divider" },
            "& ul > li": { py: 0.625, borderBottom: 1, borderColor: "divider" },
            "& blockquote": { mx: 0, my: 1.5, px: 2, py: 0.5, borderLeft: 3, borderColor: "divider", color: "text.secondary" },
            "& code": { fontFamily: MONO, fontSize: "0.75rem", color: "#3d4656" },
            "& table": { borderCollapse: "collapse", my: 1.5, fontSize: "0.8125rem", fontVariantNumeric: "tabular-nums", display: "block", overflowX: "auto", maxWidth: "100%" },
            "& th": { textAlign: "left", fontSize: "0.75rem", fontWeight: 600, color: "text.secondary", bgcolor: "#f9fafb", whiteSpace: "nowrap" },
            "& th, & td": { px: 1.5, py: 0.75, borderBottom: 1, borderColor: "divider" },
        }}>
            <Markdown
                remarkPlugins={[remarkGfm]}
                disallowedElements={["img"]}
                components={{
                    li: Item,
                    a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
                }}
            >{markdown}</Markdown>
        </Box>
    );
}
