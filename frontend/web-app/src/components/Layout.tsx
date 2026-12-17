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
import { Brand, ErrorAlert, ErrorBoundary, Loading, useWide } from "./common";
import { PageFailed } from "../pages/MessagePages";

const WIDTH = 232;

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
            {!wide && <AppBar position="fixed">
                <Toolbar sx={{ gap: 1 }}>
                    <IconButton color="inherit" edge="start" onClick={() => setMenuOpen(true)} aria-label="open menu" aria-haspopup="dialog"><MenuIcon /></IconButton>
                    <Box sx={{ flexGrow: 1 }}><Brand /></Box>
                    <Chip size="small" label={me?.role} color="primary" />
                    <Tooltip title="Sign out">
                        <IconButton onClick={logout} aria-label="sign out" sx={{ color: "text.secondary" }}><LogoutIcon fontSize="small" /></IconButton>
                    </Tooltip>
                </Toolbar>
            </AppBar>}
            <Drawer
                variant={wide ? "permanent" : "temporary"} open={wide || menuOpen} onClose={() => setMenuOpen(false)}
                sx={{ width: { md: WIDTH }, flexShrink: 0, "& .MuiDrawer-paper": { width: WIDTH, boxSizing: "border-box" } }}
            >
                <Toolbar sx={{ px: 2.5 }}>{wide ? <Brand /> : <Typography variant="subtitle1" noWrap>{me?.display_name}</Typography>}</Toolbar>
                <List component="nav" aria-label="Main menu" onClick={() => setMenuOpen(false)} sx={{ px: 1.5, pt: 2, display: "grid", gap: 0.5 }}>
                    {items.filter((i) => i.show).map((i) => (
                        <ListItemButton
                            key={i.to} component={NavLink} to={i.to} end={i.to === "/"}
                            sx={{
                                py: 0.75, px: 1.5, color: "rgba(255, 255, 255, 0.74)", "& .MuiListItemIcon-root": { color: "rgba(255, 255, 255, 0.5)" }, "&:hover": { bgcolor: "rgba(255, 255, 255, 0.06)" },
                                "&.active": { bgcolor: "rgba(140, 160, 255, 0.24)", color: "#fff", boxShadow: "inset 3px 0 0 #a5b4ff", "& .MuiListItemIcon-root": { color: "#fff" } },
                            }}
                        >
                            <ListItemIcon sx={{ minWidth: 34, "& svg": { fontSize: 20 } }}>{i.icon}</ListItemIcon>
                            <ListItemText primary={i.label} slotProps={{ primary: { sx: { fontSize: "0.875rem", fontWeight: 600 } } }} />
                        </ListItemButton>
                    ))}
                </List>
                <Box sx={{ mt: "auto", mx: 1.5, mb: 1.5, p: 1.5, pt: 2, borderTop: "1px solid rgba(255, 255, 255, 0.1)" }}>
                    {wide && (
                        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 1.5 }}>
                            <Box aria-hidden sx={{ width: 32, height: 32, borderRadius: "50%", display: "grid", placeItems: "center", flexShrink: 0, bgcolor: "rgba(140, 160, 255, 0.22)", color: "#dfe5ff", fontSize: "0.8125rem", fontWeight: 700 }}>
                                {(me?.display_name ?? "?").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
                            </Box>
                            <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                                <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>{me?.display_name}</Typography>
                                <Typography variant="caption" component="div" sx={{ color: "rgba(255, 255, 255, 0.6)" }}>{me?.role}</Typography>
                            </Box>
                            <Tooltip title="Sign out">
                                <IconButton onClick={logout} aria-label="sign out" sx={{ color: "rgba(255, 255, 255, 0.7)" }}><LogoutIcon fontSize="small" /></IconButton>
                            </Tooltip>
                        </Box>
                    )}
                    <Typography variant="caption" component="div" sx={{ fontSize: "0.75rem", color: "rgba(255, 255, 255, 0.78)" }}>
                        Groups: {me?.access_groups.join(", ") || "none"}
                        <br />Synthetic demo data only.
                    </Typography>
                    <Button size="small" sx={{ mt: 1, ml: -1, textAlign: "left", color: "#aebcff" }} onClick={() => { setMenuOpen(false); everywhere.reset(); setEverywhereOpen(true); }}>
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
            <Box component="main" sx={{ flexGrow: 1, px: { xs: 2, md: 3 }, py: { xs: 2, md: 4 }, minWidth: 0, maxWidth: 1360, mx: "auto", width: "100%" }}>
                {!wide && <Toolbar />}
                <ErrorBoundary at={pathname} fallback={<PageFailed />}>
                    <Suspense fallback={<Loading />}>
                        <Outlet />
                    </Suspense>
                </ErrorBoundary>
            </Box>
        </Box>
    );
}
