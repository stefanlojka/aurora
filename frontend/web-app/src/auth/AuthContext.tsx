import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, setUnauthorizedHandler, tokenStore } from "../api/client";
import type { Me } from "../api/types";
import { SIGN_IN_OPTIONS } from "./companySignIn";
import { otherTabs } from "./otherTabs";

interface AuthState {
    me: Me | null;
    loading: boolean;
    /** Why the stored session couldn't be checked (the API is down, for example). */
    error: unknown;
    retry: () => void;
    login: (email: string, password: string) => Promise<void>;
    /** The second half of signing in with a company account: with what the company's page sent back. */
    finishCompanySignIn: (proof: { code: string; state: string }) => Promise<void>;
    /** Ends the user's sessions in this browser, even when the server can't be reached. */
    logout: () => void;
    /** Ends all sessions of the user. Fails when the server can't be reached: the others would go on. */
    logoutEverywhere: () => Promise<void>;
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
        otherTabs.forget();
        setMe(null);
        setError(null);
        // Everything the user has seen goes. The sign-in page may be waiting for its own question.
        queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== SIGN_IN_OPTIONS });
        queryClient.getMutationCache().clear();
    }, [queryClient]);

    // Ends this tab's session on the server too: its token stops working.
    const endSession = useCallback(() => {
        const token = tokenStore.get();
        if (!token) return clearSession();
        api.post("/auth/logout").catch(() => {}).finally(() => {
            // Somebody may have signed in again while the server was slow.
            if (tokenStore.get() === token) clearSession();
        });
    }, [clearSession]);

    const logout = useCallback(() => {
        if (me) otherTabs.tell(me.id);
        endSession();
    }, [me, endSession]);

    const logoutEverywhere = useCallback(async () => {
        await api.post("/auth/logout-everywhere");
        if (me) otherTabs.tell(me.id);
        clearSession();
    }, [me, clearSession]);

    // The user signed out in another tab: at once, or when this tab wakes up.
    useEffect(() => {
        if (!me) return;
        const check = () => { if (otherTabs.signedOut(me.id)) endSession(); };
        window.addEventListener("storage", check);
        window.addEventListener("pageshow", check);
        document.addEventListener("visibilitychange", check);
        return () => {
            window.removeEventListener("storage", check);
            window.removeEventListener("pageshow", check);
            document.removeEventListener("visibilitychange", check);
        };
    }, [me, endSession]);

    // A refused token (401) reaches the handler above. Any other failure says nothing about the
    // session, so it is kept.
    const restore = useCallback(() => {
        if (!tokenStore.get()) return;
        setLoading(true);
        setError(null);
        api
            .get<Me>("/auth/me")
            .then((user) => { if (otherTabs.signedOut(user.id)) endSession(); else setMe(user); })
            .catch((err) => { if (tokenStore.get()) setError(err); })
            .finally(() => setLoading(false));
    }, [endSession]);

    useEffect(() => {
        setUnauthorizedHandler(clearSession);
        restore();
    }, [clearSession, restore]);

    const begin = useCallback(async (path: string, proof: object) => {
        const res = await api.post<{ access_token: string }>(path, proof);
        tokenStore.set(res.access_token);
        const user = await api.get<Me>("/auth/me");
        otherTabs.signedIn(user.id);
        setMe(user);
    }, []);
    const login = useCallback((email: string, password: string) => begin("/auth/token", { email, password }), [begin]);
    const finishCompanySignIn = useCallback((proof: { code: string; state: string }) => begin("/auth/oidc/finish", proof), [begin]);

    const value = useMemo<AuthState>(
        () => ({ me, loading, error, retry: restore, login, finishCompanySignIn, logout, logoutEverywhere, can: (p: string) => Boolean(me?.permissions.includes(p)) }),
        [me, loading, error, restore, login, finishCompanySignIn, logout, logoutEverywhere],
    );
    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error("useAuth outside AuthProvider");
    return ctx;
}
