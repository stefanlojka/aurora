import type { ReactNode } from "react";
import { Button, Typography } from "@mui/material";
import { Link as RouterLink } from "react-router";
import { PageTitle } from "../components/common";
import { useAuth } from "../auth/AuthContext";

function MessagePage({ title, text, to = "/", link = "Go to the overview" }: { title: string; text: string; to?: string; link?: string }) {
    return (
        <>
            <PageTitle title={title} />
            <Typography sx={{ mb: 2 }}>{text}</Typography>
            <Button variant="outlined" component={RouterLink} to={to}>{link}</Button>
        </>
    );
}

export function NotFoundPage() {
    return <MessagePage title="Page not found" text="There is no page at this address." />;
}

/** Shown when a page's code can't be loaded. After an update the server no longer has the files an open tab asks for. */
export function PageNotLoaded() {
    return (
        <>
            <PageTitle title="This page couldn't be loaded" />
            <Typography sx={{ mb: 2 }}>The connection failed, or AURORA was updated since you opened this tab.</Typography>
            <Button variant="outlined" onClick={() => location.reload()}>Load again</Button>
        </>
    );
}

/** Shown when a page fails because of a mistake in AURORA itself. */
export function PageFailed() {
    return (
        <>
            <PageTitle title="Something went wrong on this page" />
            <Typography sx={{ mb: 2 }}>Nothing you saved is lost. If it happens again, tell an administrator what you were doing.</Typography>
            <Button variant="outlined" onClick={() => location.reload()}>Load again</Button>
        </>
    );
}

/** The API answers the same for a missing document and one outside the user's groups; so does this page. */
export function DocumentNotFoundPage() {
    return (
        <MessagePage
            title="Document not found" text="It doesn't exist, was deleted, or belongs to a group you don't have access to."
            to="/documents" link="Go to the documents"
        />
    );
}

/** Shows a page only to users with the permission. A courtesy: the API enforces every permission itself. */
export function Require({ permission, children }: { permission: string; children: ReactNode }) {
    const { can } = useAuth();
    if (can(permission)) return children;
    return <MessagePage title="No access" text="Your role doesn't include this page. An administrator can change your role." />;
}
