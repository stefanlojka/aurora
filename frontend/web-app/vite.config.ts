import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the Vite server proxies API calls to the backend, so the
// browser talks to a single origin exactly as it does behind nginx in Docker.
export default defineConfig({
    plugins: [react()],
    server: {
        port: 5173,
        proxy: { "/api": "http://localhost:8000" },
    },
    build: { sourcemap: false, chunkSizeWarningLimit: 1500 },
});
