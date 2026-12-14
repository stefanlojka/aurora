import { Suspense, useEffect, useState } from "react";
import {
    AppBar, Box, Chip, CircularProgress, Drawer, IconButton, List, ListItemButton, ListItemIcon, ListItemText, Toolbar, Tooltip, Typography,
} from "@mui/material";
import DashboardIcon from "@mui/icons-material/Dashboard";
import DescriptionIcon from "@mui/icons-material/Description";
import RateReviewIcon from "@mui/icons-material/RateReview";
import ScienceIcon from "@mui/icons-material/Science";
import AdminPanelSettingsIcon from "@mui/icons-material/AdminPanelSettings";
import LogoutIcon from "@mui/icons-material/Logout";
import MenuIcon from "@mui/icons-material/Menu";
import { NavLink, Outlet } from "react-router";
import { useAuth } from "../auth/AuthContext";
import { useWide } from "./common";

const WIDTH = 220;

export function Layout() {
    const { me, logout, can } = useAuth();
    // On a narrow window the menu opens over the page instead of standing beside it.
    const wide = useWide();
    const [menuOpen, setMenuOpen] = useState(false);
    useEffect(() => { if (wide) setMenuOpen(false); }, [wide]);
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
                </Box>
            </Drawer>
            <Box component="main" sx={{ flexGrow: 1, p: { xs: 2, md: 3 }, minWidth: 0 }}>
                <Toolbar />
                <Suspense fallback={<Box sx={{ p: 4, textAlign: "center" }}><CircularProgress aria-label="loading the page" /></Box>}>
                    <Outlet />
                </Suspense>
            </Box>
        </Box>
    );
}
