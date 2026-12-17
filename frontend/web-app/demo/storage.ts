// Imported first. Each visit starts afresh, and a browser may forbid storage to a page that is
// shown inside another site, as Hugging Face shows this one. So the demo keeps it in memory.

class MemoryStorage implements Storage {
    readonly #items = new Map<string, string>();
    get length() { return this.#items.size; }
    key(index: number) { return [...this.#items.keys()][index] ?? null; }
    getItem(key: string) { return this.#items.get(key) ?? null; }
    setItem(key: string, value: string) { this.#items.set(key, String(value)); }
    removeItem(key: string) { this.#items.delete(key); }
    clear() { this.#items.clear(); }
}

for (const name of ["sessionStorage", "localStorage"]) {
    Object.defineProperty(window, name, { value: new MemoryStorage(), configurable: true });
}
sessionStorage.setItem("aurora.token", "demo"); // already signed in

export {};
