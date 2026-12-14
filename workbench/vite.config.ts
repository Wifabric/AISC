/// <reference types="vitest/config" />
import { realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// @ts-expect-error process is a nodejs global
const host = process.env.TAURI_DEV_HOST;

// https://vite.dev/config/
export default defineConfig(async () => ({
  // Rollup resolves index.html to its real path, including on Windows junctions.
  root: realpathSync(fileURLToPath(new URL(".", import.meta.url))),
  plugins: [vue()],
  // Lowering logical assignments while minifying xterm 6's ESM drops a
  // local binding in requestMode. WebView2 supports native ||=, &&= and ??=.
  esbuild: { supported: { "logical-assignment": true } },
  // Keep the terminal protocol directly importable from the shipped app.
  build: {
    rollupOptions: {
      input: {
        index: fileURLToPath(new URL("./index.html", import.meta.url)),
        terminalProtocol: fileURLToPath(new URL("./src/features/terminal/terminalProtocol.ts", import.meta.url)),
      },
      preserveEntrySignatures: "allow-extension",
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.ts"],
    setupFiles: ["src/test-setup.ts"],
  },

  // Vite options tailored for Tauri development and only applied in `tauri dev` or `tauri build`
  //
  // 1. prevent Vite from obscuring rust errors
  clearScreen: false,
  // 2. tauri expects a fixed port, fail if that port is not available.
  //    9000/9001 avoid the Windows excluded-port ranges (observed 2026-08-14:
  //    the default 1420/1421 fall inside 1335-1434 and fail with EACCES).
  server: {
    port: 9000,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 9001,
        }
      : undefined,
    watch: {
      // 3. tell Vite to ignore watching `src-tauri`
      ignored: ["**/src-tauri/**"],
    },
  },
}));
