/**
 * Vitest setup (jsdom). 手测 r5 收尾 (2026-09-12): jsdom does not implement
 * Element.scrollIntoView — the command palette's cursor-follow scroll threw
 * unhandled rejections on every run, leaving `vitest run` exit=1 even with
 * all 481 tests passing (a masked gate). Stub it globally here.
 */
if (typeof Element !== "undefined" && !Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}

// Node 26 ships experimental native localStorage that shadows jsdom's
// `window.localStorage` (panelLayout tests read it directly, so a bare
// `vitest run` on Node 26 fails with "Cannot read properties of undefined").
// Provide a minimal in-memory shim so tests don't depend on the Node runtime.
if (typeof window !== "undefined" && !window.localStorage) {
  const store = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    value: {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, String(v)); },
      removeItem: (k: string) => { store.delete(k); },
      clear: () => { store.clear(); },
      key: (i: number) => [...store.keys()][i] ?? null,
      get length() { return store.size; },
    },
    configurable: true,
  });
}
