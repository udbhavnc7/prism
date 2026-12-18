import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { bundledNotices } from "./bundledNotices.mjs";

// The UI talks to the FastAPI backend through `/api`, which the dev server
// proxies to the backend origin. Override VITE_API_TARGET if the backend runs
// on a different host or port; set VITE_API_BASE for non-proxied deployments.
const apiTarget = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [tailwindcss(), react(), bundledNotices()],
  css: {
    postcss: {
      plugins: [],
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-three": ["three", "@react-three/fiber", "@shadergradient/react", "@react-spring/three", "three-stdlib", "camera-controls"],
          "vendor-echarts": ["echarts"],
          "vendor-motion": ["framer-motion", "lucide-react"],
          "vendor-neat": ["@firecms/neat"],
        },
      },
    },
  },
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
