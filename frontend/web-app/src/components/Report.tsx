import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** A model's evaluation report. */
export default function Report({ markdown }: { markdown: string }) {
    return <Markdown remarkPlugins={[remarkGfm]}>{markdown}</Markdown>;
}
