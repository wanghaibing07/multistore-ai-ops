import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

function resolveFrontendCacheDir(): string {
  const configUrl = (import.meta as { url: string }).url;
  const decoded = decodeURIComponent(
    configUrl.replace(/^file:\/\/(?:localhost)?/i, ""),
  );
  const normalized = /^\/[A-Za-z]:\//.test(decoded) ? decoded.slice(1) : decoded;
  const dir = normalized.replace(/\/[^/]+$/, "");
  return `${dir}/node_modules/.vite`;
}

function stripBlankLineWhitespace() {
  return {
    name: "strip-blank-line-whitespace",
    generateBundle(_options: unknown, bundle: Record<string, { type: string; code?: string }>) {
      for (const output of Object.values(bundle)) {
        if (output.type === "chunk" && typeof output.code === "string") {
          output.code = output.code.replace(/^[ \t]+$/gm, "");
        }
      }
    },
  };
}

export default defineConfig({
  cacheDir: resolveFrontendCacheDir(),
  plugins: [react(), stripBlankLineWhitespace()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("lucide-react")) return "vendor-icons";
          if (
            id.includes("react-day-picker") ||
            id.includes("date-fns") ||
            id.includes("@date-fns")
          ) {
            return "vendor-calendar";
          }
          if (id.includes("@tanstack")) {
            return "vendor-table";
          }
          if (id.includes("cmdk") || id.includes("@radix-ui")) {
            return "vendor-cmdk";
          }
          if (id.includes("sonner")) {
            return "vendor-toast";
          }
          if (id.includes("@floating-ui")) {
            return "vendor-floating";
          }
          if (id.includes("number-flow")) {
            return "vendor-number-flow";
          }
          if (
            id.includes("react-router") ||
            id.includes("react-dom") ||
            id.includes("/react/") ||
            id.includes("\\react\\") ||
            id.includes("scheduler")
          ) {
            return "vendor-react";
          }
          return undefined;
        },
      },
    },
  },
});
