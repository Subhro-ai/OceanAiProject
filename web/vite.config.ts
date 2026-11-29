import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `vite build --mode static` makes a copy that needs no server: relative asset paths, run data from data/
export default defineConfig(({ mode }) => ({
  base: mode === "static" ? "./" : "/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:7860", changeOrigin: true } },
  },
}));
