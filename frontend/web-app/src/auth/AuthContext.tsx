import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, setUnauthorizedHandler, tokenStore } from "../api/client";
import type { Me } from "../api/types";

interface AuthState {
    me: Me | null;
    loading: boolean;
    login: (email: string, password: string) => Promise<void>;
    logout: () => void;
    can: (permission: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
    const [me, setMe] = useState<Me | null>(null);
    const [loading, setLoading] = useState(Boolean(tokenStore.get()));
    const queryClient = useQueryClient();

    const logout = useCallback(() => {
        tokenStore.clear();
        setMe(null);
        queryClient.clear();
    }, [queryClient]);

    useEffect(() => {
        setUnauthorizedHandler(logout);
        if (!tokenStore.get()) return;
        api
            .get<Me>("/auth/me")
            .then(setMe)
            .catch(logout)
            .finally(() => setLoading(false));
    }, [logout]);

    const login = useCallback(async (email: string, password: string) => {
        const res = await api.post<{ access_token: string }>("/auth/token", { email, password });
        tokenStore.set(res.access_token);
        setMe(await api.get<Me>("/auth/me"));
    }, []);

    const value = useMemo<AuthState>(
        () => ({ me, loading, login, logout, can: (p: string) => Boolean(me?.permissions.includes(p)) }),
        [me, loading, login, logout],
    );
    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error("useAuth outside AuthProvider");
    return ctx;
}
