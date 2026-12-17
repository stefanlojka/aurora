import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The demo: static files that need no server of ours (ADR 0016).
export default defineConfig({
    root: fileURLToPath(new URL("./demo", import.meta.url)),
    base: "./", // works in any folder of any host
    plugins: [react()],
    // Only the web app and the sample documents (never the repo root, which may hold .env).
    server: {
        port: 5174,
        fs: {
            allow: [
                fileURLToPath(new URL(".", import.meta.url)),
                fileURLToPath(new URL("../../samples", import.meta.url)),
            ],
        },
    },
    build: {
        outDir: fileURLToPath(new URL("./dist-demo", import.meta.url)),
        emptyOutDir: true,
        assetsInlineLimit: 0,
        chunkSizeWarningLimit: 2000,
        license: { fileName: "LICENSES.md" }, // of the packages it contains
    },
});
