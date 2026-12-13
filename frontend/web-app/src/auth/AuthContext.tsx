import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, setUnauthorizedHandler, tokenStore } from "../api/client";
import type { Me } from "../api/types";

interface AuthState {
    me: Me | null;
    loading: boolean;
    /** Why the stored session couldn't be checked (the API is down, for example). */
    error: unknown;
    retry: () => void;
    login: (email: string, password: string) => Promise<void>;
    logout: () => void;
    can: (permission: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
    const [me, setMe] = useState<Me | null>(null);
    const [loading, setLoading] = useState(Boolean(tokenStore.get()));
    const [error, setError] = useState<unknown>(null);
    const queryClient = useQueryClient();

    // Forget the session in this tab (the server already refused the token).
    const clearSession = useCallback(() => {
        tokenStore.clear();
        setMe(null);
        setError(null);
        queryClient.clear();
    }, [queryClient]);

    // Signing out ends the session on the server too: every token of this user stops working.
    const logout = useCallback(() => {
        if (tokenStore.get()) api.post("/auth/logout").catch(() => {}).finally(clearSession);
        else clearSession();
    }, [clearSession]);

    // A refused token (401) reaches the handler above. Any other failure says nothing about the
    // session, so it is kept.
    const restore = useCallback(() => {
        if (!tokenStore.get()) return;
        setLoading(true);
        setError(null);
        api
            .get<Me>("/auth/me")
            .then(setMe)
            .catch((err) => { if (tokenStore.get()) setError(err); })
            .finally(() => setLoading(false));
    }, []);

    useEffect(() => {
        setUnauthorizedHandler(clearSession);
        restore();
    }, [clearSession, restore]);

    const login = useCallback(async (email: string, password: string) => {
        const res = await api.post<{ access_token: string }>("/auth/token", { email, password });
        tokenStore.set(res.access_token);
        setMe(await api.get<Me>("/auth/me"));
    }, []);

    const value = useMemo<AuthState>(
        () => ({ me, loading, error, retry: restore, login, logout, can: (p: string) => Boolean(me?.permissions.includes(p)) }),
        [me, loading, error, restore, login, logout],
    );
    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error("useAuth outside AuthProvider");
    return ctx;
}
