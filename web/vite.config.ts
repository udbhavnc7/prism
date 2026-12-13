import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { bundledNotices } from "./bundledNotices.mjs";

// The UI talks to the FastAPI backend through `/api`, which the dev server
// proxies to the backend origin. Override VITE_API_TARGET if the backend runs
// on a different host or port; set VITE_API_BASE for non-proxied deployments.
const apiTarget = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), bundledNotices()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
