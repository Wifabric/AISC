/**
 * b25 (T6) + fold parity (C): the Markdown render pipeline is wired into the
 * LIVE terminal pane. The pane gains an opt-in "MD" view that reads the same
 * buffered text stream (paneStreams) and renders it through the Work Records
 * preview pipeline (`RecordContent` / `recordMarkdown.ts`), including its
 * code-block folding. The raw xterm byte stream underneath stays
 * byte-identical (TUI/ANSI passthrough).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount, flushPromises } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useWorkspacesStore } from "../../../stores/workspaces";
import { useRuntimeStore } from "../../../stores/runtime";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import type { LaunchAgent, Tab } from "../../../types";
import Terminal from "../Terminal.vue";

const h = vi.hoisted(() => ({
  writes: [] as Uint8Array[],
  workspaceOpen: vi.fn().mockResolvedValue(undefined),
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  resizeSession: vi.fn().mockResolvedValue(undefined),
  writeSession: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("../../../lib/ipc", () => ({
  resizeSession: h.resizeSession,
  writeSession: h.writeSession,
  sessionReadSpool: vi.fn().mockResolvedValue({ start: 0, length: 0, bytes: "", eof: true }),
  workspaceOpen: h.workspaceOpen,
  workspaceUploadImage: vi.fn().mockResolvedValue({ relative_path: "" }),
  logUiEvent: h.logUiEvent,
  loadHistory: vi.fn().mockResolvedValue({ schema_version: 2, revision: 0, workspaces: [] }),
  saveHistory: vi.fn().mockResolvedValue(1),
  negotiateCapabilities: vi.fn(),
  listRuntimes: vi.fn().mockResolvedValue({ runtimes: [] }),
  openSession: vi.fn().mockResolvedValue({}),
  closeSession: vi.fn().mockResolvedValue({ reason: "user_close", exitCode: null }),
  ackSessionExit: vi.fn().mockResolvedValue("acknowledged"),
  getProviderStatus: vi.fn().mockResolvedValue({}),
  stopRuntime: vi.fn().mockResolvedValue({ state: "stopped" }),
  runtimeInspect: vi.fn().mockResolvedValue({ state: "stopped" }),
  runtimeStatus: vi.fn().mockResolvedValue({ snapshot: { state: "stopped" }, services: null }),
}));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => ({
  readImage: vi.fn(),
  readText: vi.fn().mockResolvedValue(""),
  writeText: vi.fn().mockResolvedValue(undefined),
}));
vi.mock("@tauri-apps/plugin-dialog", () => ({ confirm: vi.fn().mockResolvedValue(true), open: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));
vi.mock("@tauri-apps/api/window", () => ({
  getCurrentWindow: vi.fn(() => ({
    isFocused: vi.fn().mockResolvedValue(true),
    isMinimized: vi.fn().mockResolvedValue(false),
  })),
}));
vi.mock("@tauri-apps/plugin-notification", () => ({
  isPermissionGranted: vi.fn().mockResolvedValue(false),
  requestPermission: vi.fn().mockResolvedValue("denied"),
  sendNotification: vi.fn().mockResolvedValue(undefined),
}));
vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    cols = 80;
    rows = 24;
    options: Record<string, unknown> = {};
    parser = {
      registerCsiHandler(_id: unknown, _handler: (params: (number | number[])[]) => boolean) {
        return { dispose() {} };
      },
    };
    loadAddon(addon: { activate?: (t: unknown) => void }) {
      addon?.activate?.(this);
    }
    resize(cols: number, rows: number) {
      this.cols = cols;
      this.rows = rows;
    }
    open() {}
    write(d: unknown) {
      h.writes.push(d as Uint8Array);
    }
    writeln() {}
    onData() {}
    onSelectionChange() {}
    attachCustomKeyEventHandler() {}
    dispose() {}
    refresh() {}
    focus() {}
    clear() {}
    scrollToTop() {}
    scrollToBottom() {}
    getSelection() {
      return "";
    }
    paste() {}
  },
}));
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    fit() {}
    proposeDimensions() {
      return { cols: 118, rows: 30 };
    }
    dispose() {}
  },
}));
vi.mock("@xterm/addon-webgl", () => ({
  WebglAddon: class {
    onContextLoss() {}
    dispose() {}
  },
}));
vi.mock("@xterm/addon-search", () => ({
  SearchAddon: class {
    onDidChangeResults() {}
    findNext() {}
    findPrevious() {}
    clearDecorations() {}
    dispose() {}
  },
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const ANSI_HEAD = "\x1b[2mHere is the plan\x1b[0m";
const RAW = [
  ANSI_HEAD,
  "```ts",
  "const x = 1;",
  "```",
  "- opened /root/app/src/file.ts:42",
  "",
].join("\n");

function bareTab(id: string, agent: LaunchAgent = "bash"): Tab {
  const paneId = id;
  return {
    tabId: id,
    agent,
    title: agent,
    sessionId: "sid-1",
    sessionState: "running",
    exit: null,
    savedTabId: null,
    tree: { kind: "pane", paneId, sessionType: agent },
    activePaneId: paneId,
    panes: { [paneId]: { sessionId: "sid-1", sessionState: "running", exit: null } },
  };
}

function writtenRaw(): string {
  return h.writes.map((w) => new TextDecoder().decode(w)).join("");
}

async function mountWithStream() {
  const ws = useWorkspacesStore();
  ws.launcher.workspace.value = "C:/ws";
  ws.launcher.runtimeId.value = "rid-1";
  await ws.launcher.initTabs([]);
  const inst = ws.runtimes[0]!;
  const tab = bareTab("t1");
  inst.tabs.value = [tab];
  const runtime = useRuntimeStore();
  runtime.activeTabId = "t1";
  // File opens go through the Explorer store (the layer contract forbids a
  // component from importing `workspaceOpen` directly).
  useWorkspaceExplorerStore().workspace = "C:/ws";
  const paneId = tab.activePaneId;
  inst.paneStreams.value[paneId] = [Buffer.from(RAW, "utf-8").toString("base64")];
  inst.streamCursor.value[paneId] = 1;
  const wrapper = mount(Terminal, {
    props: { tabId: "t1", paneId },
    global: { plugins: [i18n] },
  });
  await flushPromises();
  return { wrapper, paneId };
}

beforeEach(() => {
  setActivePinia(createPinia());
  vi.clearAllMocks();
  h.writes.length = 0;
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = ResizeObserverStub;
});
afterEach(() => {
  vi.useRealTimers();
});

describe("Terminal Markdown view (b25 preview parity)", () => {
  it("keeps the raw PTY bytes as passthrough before the view is opened", async () => {
    const { wrapper } = await mountWithStream();
    const raw = writtenRaw();
    expect(raw).toContain(ANSI_HEAD);
    expect(raw).toContain("const x = 1;");
    wrapper.unmount();
  });

  it("renders the MD view through the Work Records preview pipeline", async () => {
    const { wrapper } = await mountWithStream();
    await wrapper.get('[data-testid="markdown-toggle"]').trigger("click");
    await flushPromises();

    const overlay = wrapper.get('[data-testid="markdown-overlay"]');
    // Same renderer/DOM shape as the preview: real markdown elements, not the
    // terminal's `── ts ──` SGR header lines.
    expect(overlay.find(".record-markdown").exists()).toBe(true);
    expect(overlay.text()).toContain("Here is the plan");
    expect(overlay.find("pre code").exists()).toBe(true);
    expect(overlay.text()).toContain("const x = 1;");
    expect(overlay.find("li").exists()).toBe(true);
    expect(overlay.text()).not.toContain("── ts ──");
    expect(overlay.text()).toContain("opened /root/app/src/file.ts:42");
    expect(wrapper.find('[data-testid="markdown-output"]').exists()).toBe(true);

    // live xterm bytes are still the untouched raw stream (ANSI preserved)
    expect(writtenRaw()).toContain(ANSI_HEAD);
    wrapper.unmount();
  });

  it("folds a code block in the MD view through the shared preview fold header", async () => {
    const { wrapper } = await mountWithStream();
    await wrapper.get('[data-testid="markdown-toggle"]').trigger("click");
    await flushPromises();

    const header = wrapper.get('[data-testid="markdown-overlay"] button.record-code-fold');
    expect(header.text()).toContain("ts");
    expect(header.attributes("aria-expanded")).toBe("true");
    const block = wrapper.get('[data-testid="markdown-overlay"] .record-code-block');
    expect(block.classes()).not.toContain("record-code-folded");

    await header.trigger("click");
    expect(block.classes()).toContain("record-code-folded");
    expect(header.attributes("aria-expanded")).toBe("false");
    wrapper.unmount();
  });

  it("opens a clicked MD path through the same record link path as the preview", async () => {
    const { wrapper } = await mountWithStream();
    await wrapper.get('[data-testid="markdown-toggle"]').trigger("click");
    await flushPromises();

    const link = wrapper.get('[data-testid="markdown-overlay"] a[data-record-href]');
    await link.trigger("click");
    await flushPromises();
    expect(h.workspaceOpen).toHaveBeenCalledWith("C:/ws", "src/file.ts");
    wrapper.unmount();
  });

  it("opens at the live tail and returns there on every reopen", async () => {
    const scrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => 640 });
    try {
      const { wrapper } = await mountWithStream();
      const toggle = wrapper.get('[data-testid="markdown-toggle"]');

      await toggle.trigger("click");
      await flushPromises();
      const first = wrapper.get('[data-testid="markdown-output"]').element as HTMLElement;
      expect(first.scrollTop).toBe(640);

      // Back to raw, then open MD again: same (bottom) position, no jump.
      await toggle.trigger("click");
      await flushPromises();
      expect(wrapper.find('[data-testid="markdown-output"]').exists()).toBe(false);
      await toggle.trigger("click");
      await flushPromises();
      const reopened = wrapper.get('[data-testid="markdown-output"]').element as HTMLElement;
      expect(reopened.scrollTop).toBe(640);
      wrapper.unmount();
    } finally {
      if (scrollHeight) Object.defineProperty(HTMLElement.prototype, "scrollHeight", scrollHeight);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).scrollHeight;
    }
  });
});
