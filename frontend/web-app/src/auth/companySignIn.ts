import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { SignInOptions } from "../api/types";

// Signing in with a company account leaves AURORA for the company's sign-in page, which sends the
// browser back to /signed-in. The tab remembers the page that was asked for meanwhile.
// (docs/security/company-sign-in.md)

export const SIGN_IN_OPTIONS = "sign-in-options";
const RETURN_TO = "aurora.return-to";

/** Only AURORA's own pages: a browser reads "//example.org" as another site's address. */
export const isOwnPage = (address: string) => /^\/(?![/\\])/.test(address) && !/^\/signed-in\b/.test(address);

export const returnTo = {
    get: () => {
        const address = sessionStorage.getItem(RETURN_TO) ?? "/";
        return isOwnPage(address) ? address : "/";
    },
    clear: () => sessionStorage.removeItem(RETURN_TO),
};

/** The ways to sign in here. Asked once: they change only when AURORA is restarted. */
export function useSignInOptions() {
    return useQuery({ queryKey: [SIGN_IN_OPTIONS], queryFn: () => api.get<SignInOptions>("/auth/options"), staleTime: Infinity, retry: false });
}

export async function goToCompanySignIn() {
    const { url } = await api.post<{ url: string }>("/auth/oidc/start");
    sessionStorage.setItem(RETURN_TO, location.pathname + location.search);
    location.assign(url);
}
