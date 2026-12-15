// Each tab signs in on its own, so each has its own session. Signing out means this browser,
// though, for example on a shared computer. So a sign-out leaves a note in localStorage, which
// all tabs share, and the user's other tabs end their sessions too.
//
// A tab remembers the note it found when it signed in. Another one means that the user has signed
// out since. Comparing notes needs no clock, and works in a tab that was asleep at the time.

const SEEN = "aurora.signed-out-before";
// No session lives that long, so no tab needs an older note. Each holds a user's id.
const KEEP_MS = 7 * 24 * 3600 * 1000;
const noteOf = (userId: string) => localStorage.getItem(`aurora.signed-out.${userId}`);

export const otherTabs = {
    /** This user signs out here, so their other tabs should too. */
    tell: (userId: string) => {
        for (const key of Object.keys(localStorage)) {
            if (key.startsWith("aurora.signed-out.") && parseInt(localStorage.getItem(key) ?? "") < Date.now() - KEEP_MS) localStorage.removeItem(key);
        }
        localStorage.setItem(`aurora.signed-out.${userId}`, `${Date.now()}-${Math.random()}`);
    },
    /** This user has just signed in here: earlier sign-outs don't count. */
    signedIn: (userId: string) => {
        const note = noteOf(userId);
        if (note) sessionStorage.setItem(SEEN, note);
        else sessionStorage.removeItem(SEEN);
    },
    /** Whether the user has signed out in another tab since this one signed in. */
    signedOut: (userId: string) => {
        const note = noteOf(userId);
        return note !== null && note !== sessionStorage.getItem(SEEN);
    },
    forget: () => sessionStorage.removeItem(SEEN),
};
