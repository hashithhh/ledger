import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Served by the Ledger API under /ui/ (same origin, so the API key never crosses origins).
// `npm run dev` proxies /v1 to a local API on :8080.
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  server: { proxy: { "/v1": "http://127.0.0.1:8080" } },
});
