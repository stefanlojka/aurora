import { Suspense, useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
    AppBar, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Drawer, IconButton, List, ListItemButton, ListItemIcon, ListItemText, Toolbar, Tooltip, Typography,
} from "@mui/material";
import DashboardIcon from "@mui/icons-material/Dashboard";
import DescriptionIcon from "@mui/icons-material/Description";
import RateReviewIcon from "@mui/icons-material/RateReview";
import ScienceIcon from "@mui/icons-material/Science";
import AdminPanelSettingsIcon from "@mui/icons-material/AdminPanelSettings";
import LogoutIcon from "@mui/icons-material/Logout";
import MenuIcon from "@mui/icons-material/Menu";
import { NavLink, Outlet, useLocation } from "react-router";
import { useAuth } from "../auth/AuthContext";
import { ErrorAlert, ErrorBoundary, Loading, useWide } from "./common";
import { PageFailed } from "../pages/MessagePages";

const WIDTH = 220;

export function Layout() {
    const { me, logout, logoutEverywhere, can } = useAuth();
    // On a narrow window the menu opens over the page instead of standing beside it.
    const wide = useWide();
    const [menuOpen, setMenuOpen] = useState(false);
    useEffect(() => { if (wide) setMenuOpen(false); }, [wide]);
    const { pathname } = useLocation();
    const [everywhereOpen, setEverywhereOpen] = useState(false);
    const everywhere = useMutation({ mutationFn: logoutEverywhere });
    const items = [
        { to: "/", label: "Overview", icon: <DashboardIcon />, show: can("overview:read") },
        { to: "/documents", label: "Documents", icon: <DescriptionIcon />, show: can("documents:read") },
        { to: "/review", label: "Review queue", icon: <RateReviewIcon />, show: can("documents:review") },
        { to: "/models", label: "Models", icon: <ScienceIcon />, show: can("models:read") },
        { to: "/admin", label: "Administration", icon: <AdminPanelSettingsIcon />, show: can("audit:read") },
    ];
    return (
        <Box sx={{ display: "flex" }}>
            <AppBar position="fixed" sx={{ zIndex: (t) => ({ md: t.zIndex.drawer + 1 }) }} elevation={0}>
                <Toolbar>
                    {!wide && (
                        <IconButton color="inherit" edge="start" onClick={() => setMenuOpen(true)} aria-label="open menu" aria-haspopup="dialog" sx={{ mr: 1 }}><MenuIcon /></IconButton>
                    )}
                    <Typography variant="h6" sx={{ flexGrow: 1, letterSpacing: 2 }}>AURORA</Typography>
                    {wide && <Typography variant="body2" sx={{ mr: 1 }}>{me?.display_name}</Typography>}
                    <Chip size="small" label={me?.role} sx={{ mr: 1, color: "inherit", borderColor: "rgba(255,255,255,.5)" }} variant="outlined" />
                    <Tooltip title="Sign out">
                        <IconButton color="inherit" onClick={logout} aria-label="sign out"><LogoutIcon /></IconButton>
                    </Tooltip>
                </Toolbar>
            </AppBar>
            <Drawer
                variant={wide ? "permanent" : "temporary"} open={wide || menuOpen} onClose={() => setMenuOpen(false)}
                sx={{ width: { md: WIDTH }, flexShrink: 0, "& .MuiDrawer-paper": { width: WIDTH, boxSizing: "border-box" } }}
            >
                <Toolbar>{!wide && <Typography variant="subtitle1" noWrap>{me?.display_name}</Typography>}</Toolbar>
                <List component="nav" aria-label="Main menu" onClick={() => setMenuOpen(false)}>
                    {items.filter((i) => i.show).map((i) => (
                        <ListItemButton key={i.to} component={NavLink} to={i.to} end={i.to === "/"} sx={{ "&.active": { bgcolor: "action.selected" } }}>
                            <ListItemIcon sx={{ minWidth: 36 }}>{i.icon}</ListItemIcon>
                            <ListItemText primary={i.label} />
                        </ListItemButton>
                    ))}
                </List>
                <Box sx={{ mt: "auto", p: 2 }}>
                    <Typography variant="caption" color="text.secondary">
                        Groups: {me?.access_groups.join(", ") || "none"}
                        <br />Synthetic demo data only.
                    </Typography>
                    <Button size="small" sx={{ mt: 1, ml: -0.5, textAlign: "left" }} onClick={() => { setMenuOpen(false); everywhere.reset(); setEverywhereOpen(true); }}>
                        Sign out on all devices
                    </Button>
                </Box>
            </Drawer>
            <Dialog open={everywhereOpen} onClose={() => setEverywhereOpen(false)}>
                <DialogTitle>Sign out on all devices?</DialogTitle>
                <DialogContent>
                    <Typography variant="body2">
                        This ends all your sessions, here and on every other device, for example after losing a phone. Entries that aren't saved there are lost.
                    </Typography>
                    <ErrorAlert error={everywhere.error} />
                </DialogContent>
                <DialogActions>
                    <Button onClick={() => setEverywhereOpen(false)}>Cancel</Button>
                    <Button color="error" disabled={everywhere.isPending} onClick={() => everywhere.mutate()}>Sign out everywhere</Button>
                </DialogActions>
            </Dialog>
            <Box component="main" sx={{ flexGrow: 1, p: { xs: 2, md: 3 }, minWidth: 0 }}>
                <Toolbar />
                <ErrorBoundary at={pathname} fallback={<PageFailed />}>
                    <Suspense fallback={<Loading />}>
                        <Outlet />
                    </Suspense>
                </ErrorBoundary>
            </Box>
        </Box>
    );
}
