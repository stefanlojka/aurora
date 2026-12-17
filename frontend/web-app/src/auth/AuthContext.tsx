import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api, setUnauthorizedHandler, tokenStore } from "../api/client";
import type { Me } from "../api/types";
import { SIGN_IN_OPTIONS, returnTo } from "./companySignIn";
import { otherTabs } from "./otherTabs";

interface AuthState {
    me: Me | null;
    loading: boolean;
    /** Why the stored session couldn't be checked (the API is down, for example). */
    error: unknown;
    retry: () => void;
    /** What the user should know on the sign-in page. */
    notice: string | null;
    login: (email: string, password: string) => Promise<void>;
    /** The second half of signing in with a company account: with what the company's page sent back. */
    finishCompanySignIn: (proof: { code: string; state: string }) => Promise<void>;
    /** Ends the user's sessions in this browser, even when the server can't be reached. */
    logout: () => void;
    /** Ends all sessions of the user. Fails when the server can't be reached: the others would go on. */
    logoutEverywhere: () => Promise<void>;
    can: (permission: string) => boolean;
}

const OTHERS_GO_ON = "Your session had already ended, so your other devices weren't signed out. Sign in, and choose 'Sign out on all devices' again.";

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
    const [me, setMe] = useState<Me | null>(null);
    const [loading, setLoading] = useState(Boolean(tokenStore.get()));
    const [error, setError] = useState<unknown>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const queryClient = useQueryClient();
    const restoreSeq = useRef(0);

    // Forget the session in this tab (the server already refused the token).
    const clearSession = useCallback(() => {
        restoreSeq.current += 1;
        tokenStore.clear();
        otherTabs.forget();
        returnTo.clear();
        setMe(null);
        setError(null);
        setLoading(false);
        // Everything the user has seen goes. The sign-in page may be waiting for its own question.
        queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== SIGN_IN_OPTIONS });
        queryClient.getMutationCache().clear();
    }, [queryClient]);

    // Ends this tab's session on the server too: its token stops working. The screen doesn't wait for
    // that, so nothing stays visible when the server is slow.
    const endSession = useCallback(() => {
        const token = tokenStore.get();
        if (token) api.revoke(token);
        clearSession();
    }, [clearSession]);

    const logout = useCallback(() => {
        if (me) otherTabs.tell(me.id);
        endSession();
    }, [me, endSession]);

    const logoutEverywhere = useCallback(async () => {
        try {
            await api.post("/auth/logout-everywhere");
        } catch (err) {
            // The sign-in page is shown by now, so the reason has to be there.
            if (err instanceof ApiError && err.status === 401) setNotice(OTHERS_GO_ON);
            throw err;
        }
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
        const token = tokenStore.get();
        if (!token) return;
        const seq = ++restoreSeq.current;
        setLoading(true);
        setError(null);
        api
            .get<Me>("/auth/me")
            .then((user) => {
                if (restoreSeq.current !== seq || tokenStore.get() !== token) return;
                if (otherTabs.signedOut(user.id)) endSession();
                else setMe(user);
            })
            .catch((err) => {
                if (restoreSeq.current !== seq || tokenStore.get() !== token) return;
                setError(err);
            })
            .finally(() => {
                if (restoreSeq.current === seq) setLoading(false);
            });
    }, [endSession]);

    useEffect(() => {
        setUnauthorizedHandler(clearSession);
        restore();
    }, [clearSession, restore]);

    const begin = useCallback(async (path: string, proof: object) => {
        const { access_token: token } = await api.post<{ access_token: string }>(path, proof);
        let user: Me;
        try {
            user = await api.get<Me>("/auth/me", token);
        } catch (err) {
            api.revoke(token); // the user sees that signing in failed, so no session may be left
            throw err;
        }
        tokenStore.set(token);
        otherTabs.signedIn(user.id);
        setNotice(null);
        setMe(user);
    }, []);
    const login = useCallback(async (email: string, password: string) => {
        await begin("/auth/token", { email, password });
        returnTo.clear(); // left by an attempt with the company account
    }, [begin]);
    const finishCompanySignIn = useCallback((proof: { code: string; state: string }) => begin("/auth/oidc/finish", proof), [begin]);

    const value = useMemo<AuthState>(
        () => ({ me, loading, error, notice, retry: restore, login, finishCompanySignIn, logout, logoutEverywhere, can: (p: string) => Boolean(me?.permissions.includes(p)) }),
        [me, loading, error, notice, restore, login, finishCompanySignIn, logout, logoutEverywhere],
    );
    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error("useAuth outside AuthProvider");
    return ctx;
}
