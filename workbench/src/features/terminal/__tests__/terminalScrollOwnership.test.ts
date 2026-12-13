import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { mount } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useWorkspacesStore } from "../../../stores/workspaces";
import { useRuntimeStore } from "../../../stores/runtime";
import type { LaunchAgent, Tab } from "../../../types";
import Terminal from "../Terminal.vue";
import { openSession, closeSession } from "../../../lib/ipc";

const h = vi.hoisted(() => ({
  writeSession: vi.fn().mockResolvedValue(undefined),
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  dataHandler: null as ((data: string) => void) | null,
  scrollHandler: null as ((position: number) => void) | null,
  keyHandler: null as ((event: KeyboardEvent) => boolean) | null,
  csiHandler: null as ((params: (number | number[])[]) => boolean) | null,
  csiIdentifier: null as unknown,
  modeQueryHandler: null as ((params: (number | number[])[]) => boolean) | null,
  protocolInput: vi.fn(),
  parser: vi.fn(),
  output: vi.fn<(text: string, done: () => void) => void>(),
  disposed: vi.fn(),
  refresh: vi.fn(),
  webglInit: vi.fn(),
  scrollToBottom: vi.fn(),
  buffer: { active: { type: "normal", viewportY: 0, baseY: 0 } },
}));

vi.mock("../../../lib/ipc", () => ({
  resizeSession: vi.fn().mockResolvedValue(undefined),
  writeSession: h.writeSession,
  logUiEvent: h.logUiEvent,
  loadHistory: vi.fn().mockResolvedValue({ schema_version: 1, revision: 0, workspaces: [] }),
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
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "2.2.2-preview.99" }));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => ({ readText: vi.fn(), writeText: vi.fn() }));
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
    buffer = h.buffer;
    open(host: HTMLElement) {
      const viewport = document.createElement("div");
      viewport.className = "xterm-viewport";
      host.appendChild(viewport);
    }
    loadAddon(addon: { activate?: (t: unknown) => void }) { addon?.activate?.(this); }
    resize() {}
    write(data: Uint8Array, callback = () => {}) {
      const text = new TextDecoder().decode(data);
      h.parser(text);
      if (text.includes("\x1b[?1007$p")) h.modeQueryHandler!([1007]);
      h.output(text, callback);
    }
    writeln(_data: unknown, callback?: () => void) { callback?.(); }
    parser = {
      registerCsiHandler(id: { final: string; prefix?: string; intermediates?: string }, handler: (params: (number | number[])[]) => boolean) {
        if (id.prefix === "?" && id.intermediates === "$" && id.final === "p") {
          h.modeQueryHandler = handler;
        } else {
          h.csiIdentifier = id;
          h.csiHandler = handler;
        }
        return { dispose() {} };
      },
    };
    onData(handler: (data: string) => void) { h.dataHandler = handler; }
    input(data: string, user: boolean) {
      h.protocolInput(data, user);
      h.dataHandler?.(data);
    }
    onSelectionChange() {}
    attachCustomKeyEventHandler(handler: (event: KeyboardEvent) => boolean) { h.keyHandler = handler; }
    dispose() {
      h.disposed();
      h.keyHandler = null;
      h.dataHandler = null;
    }
    refresh = h.refresh;
    focus() {}
    clear() {}
    getSelection() { return ""; }
    hasSelection() { return false; }
    paste() {}
    scrollToBottom() { h.scrollToBottom(); }
  },
}));
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    term: { cols: number; rows: number } | null = null;
    activate(t: { cols: number; rows: number }) { this.term = t; }
    dispose() {}
    fit() {}
    proposeDimensions() { return { cols: 118, rows: 30 }; }
  },
}));
vi.mock("@xterm/addon-webgl", () => ({ WebglAddon: class { constructor() { h.webglInit(); } onContextLoss() {} dispose() {} } }));
vi.mock("@xterm/addon-search", () => ({
  SearchAddon: class {
    onDidChangeResults() {}
    findNext() {}
    findPrevious() {}
    clearDecorations() {}
    dispose() {}
  },
}));

class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }

function bareTab(id: string, agent: LaunchAgent = "bash"): Tab {
  const paneId = id;
  return {
    tabId: id,
    agent,
    title: agent,
    sessionId: null,
    sessionState: "idle",
    exit: null,
    savedTabId: null,
    tree: { kind: "pane", paneId, sessionType: agent },
    activePaneId: paneId,
    panes: { [paneId]: { sessionId: null, sessionState: "idle", exit: null } },
  };
}

async function mountRunningTerminal() {
  const ws = useWorkspacesStore();
  ws.launcher.workspace.value = "C:/ws";
  ws.launcher.runtimeId.value = "rid-1";
  await ws.launcher.initTabs([]);
  ws.runtimes[0].tabs.value = [bareTab("t1", "bash")];
  const runtime = useRuntimeStore();
  runtime.activeTabId = "t1";
  const tab = runtime.tabs[0];
  const paneId = tab.activePaneId;
  tab.panes[paneId].sessionState = "running";
  tab.panes[paneId].sessionId = "sid-1";
  tab.sessionState = "running";
  const wrapper = mount(Terminal, {
    props: { tabId: tab.tabId, paneId },
    global: { plugins: [i18n] },
  });
  await wrapper.vm.$nextTick();
  return { wrapper, runtime, paneId };
}

/** A negative wheel delta is an explicit user request to review history. */
function emitWheel(wrapper: ReturnType<typeof mount>, deltaY: number): void {
  wrapper.get(".terminal").element.dispatchEvent(
    new WheelEvent("wheel", { deltaY, bubbles: true, cancelable: true }),
  );
}

function keyEvent(key: string, mods: { ctrl?: boolean } = {}): KeyboardEvent {
  return {
    type: "keydown",
    key,
    code: key === "/" ? "Slash" : "",
    ctrlKey: mods.ctrl ?? false,
    metaKey: false,
    shiftKey: false,
    altKey: false,
    preventDefault: vi.fn(),
  } as unknown as KeyboardEvent;
}

function emitStream(runtime: ReturnType<typeof useRuntimeStore>, paneId: string, bytes: Uint8Array): void {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  runtime.paneStreams[paneId] = [btoa(binary)];
  runtime.streamCursor[paneId] = 1;
}

const ALT_EXIT = new Uint8Array([0x1b, 0x5b, 0x3f, 0x31, 0x30, 0x34, 0x39, 0x6c]);

beforeEach(() => {
  setActivePinia(createPinia());
  vi.clearAllMocks();
  h.output.mockReset().mockImplementation((_text, done) => done());
  h.dataHandler = null;
  h.scrollHandler = null;
  h.keyHandler = null;
  h.csiHandler = null;
  h.modeQueryHandler = null;
  h.csiIdentifier = null;
  h.buffer.active = { type: "normal", viewportY: 0, baseY: 0 };
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = ResizeObserverStub;
});

afterEach(() => { vi.useRealTimers(); });

describe("Terminal scroll ownership wiring", () => {
  it("answers the Codex alternate-scroll probe without consuming other mode queries", async () => {
    const { wrapper } = await mountRunningTerminal();
    expect(h.modeQueryHandler!([1004])).toBe(false);
    expect(h.protocolInput).not.toHaveBeenCalled();
    expect(h.modeQueryHandler!([1007])).toBe(true);
    expect(h.protocolInput).toHaveBeenCalledWith("\x1b[?1007;0$y", false);
    wrapper.unmount();
  });

  it("keeps a reviewing viewport undisturbed, then typing returns it to bottom", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();

    emitWheel(wrapper, -120);
    emitStream(runtime, paneId, new TextEncoder().encode("output\n"));
    await wrapper.vm.$nextTick();
    expect(h.scrollToBottom).not.toHaveBeenCalled();

    h.dataHandler!("x");
    expect(h.writeSession).toHaveBeenCalledWith("sid-1", [120]);
    expect(h.scrollToBottom).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("preserves 300 successive mouse reports in order without flooding PTY writes", async () => {
    vi.useFakeTimers();
    const { wrapper } = await mountRunningTerminal();
    emitWheel(wrapper, -120);
    const mouse = "\x1b[<64;3;5M";
    for (let i = 0; i < 300; i++) h.dataHandler!(mouse);
    expect(h.scrollToBottom).not.toHaveBeenCalled();
    expect(h.writeSession).not.toHaveBeenCalled();
    h.dataHandler!("x");
    expect(h.writeSession).toHaveBeenCalledTimes(1);
    expect(h.writeSession).toHaveBeenCalledWith("sid-1", Array.from(new TextEncoder().encode(mouse.repeat(300) + "x")));
    wrapper.unmount();
  });

  it("does not treat xterm focus reports as user input while reviewing", async () => {
    vi.useFakeTimers();
    const { wrapper } = await mountRunningTerminal();
    emitWheel(wrapper, -120);

    // A TUI enabling focus reporting makes xterm answer with the current focus
    // state through onData; this is not a keystroke and must preserve review.
    h.dataHandler!("\u001b[I");
    h.dataHandler!("\u001b[O");
    expect(h.scrollToBottom).not.toHaveBeenCalled();

    h.dataHandler!("x");
    expect(h.scrollToBottom).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("returns a reviewed viewport to bottom for direct Ctrl+/ PTY input", async () => {
    vi.useFakeTimers();
    const { wrapper } = await mountRunningTerminal();
    emitWheel(wrapper, -120);
    h.keyHandler!(keyEvent("/", { ctrl: true }));
    expect(h.scrollToBottom).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("scrolls back after xterm restores a live alt-screen exit", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    emitStream(runtime, paneId, ALT_EXIT);
    await wrapper.vm.$nextTick();

    // xterm restores the saved normal-buffer position during parsing; the
    // ownership correction must run after that restore, not inside the write.
    expect(h.scrollToBottom).not.toHaveBeenCalled();
    vi.advanceTimersByTime(0);
    expect(h.scrollToBottom).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("installs the Codex ED3 guard while leaving ED0 and ED2 to xterm", async () => {
    const { wrapper } = await mountRunningTerminal();

    expect(h.csiIdentifier).toEqual({ final: "J" });
    expect(h.csiHandler!([3])).toBe(true);
    expect(h.csiHandler!([])).toBe(false);
    expect(h.csiHandler!([0])).toBe(false);
    expect(h.csiHandler!([2])).toBe(false);
    wrapper.unmount();
  });

  it("does not move the viewport after alt-screen exit while reviewing", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    emitWheel(wrapper, -120);
    emitStream(runtime, paneId, ALT_EXIT);
    await wrapper.vm.$nextTick();
    vi.advanceTimersByTime(0);
    expect(h.scrollToBottom).not.toHaveBeenCalled();
    wrapper.unmount();
  });
});

describe("Terminal display recovery", () => {
  it.each([0, 1, 2])("resumes two replies after failure following %i replies", async sent => {
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    const first = "A\x1b[8$p\x1b[?1007$pB";
    const replies = ["\x1b[8;0$y", "\x1b[?1007;0$y"];
    h.parser.mockImplementationOnce(() => {
      for (const data of replies.slice(0, sent)) h.dataHandler!(data);
      throw new Error("parser");
    }).mockImplementationOnce(() => h.dataHandler!(replies[0]));
    emitStream(runtime, paneId, new TextEncoder().encode(first));
    await wrapper.vm.$nextTick();
    expect(h.writeSession.mock.calls).toEqual(
      replies.map(text => ["sid-1", Array.from(new TextEncoder().encode(text))]),
    );
    wrapper.unmount();
  });

  it("replays a failed batch silently, restores shortcuts and follows new output on the original PTY", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    const staleData = h.dataHandler!;
    const staleKey = h.keyHandler!;
    h.dataHandler!("x");
    const first = "A\x1b[?1007$pB";
    h.output.mockImplementationOnce(() => { throw new Error("parser"); });
    let complete!: () => void;
    h.output.mockImplementationOnce((_text, done) => { complete = done; });
    emitStream(runtime, paneId, new TextEncoder().encode(first));
    await wrapper.vm.$nextTick();
    expect(h.disposed).toHaveBeenCalledTimes(1);
    staleData("stale");
    staleKey(keyEvent("/", { ctrl: true }));
    runtime.paneStreams[paneId].push(btoa("C"));
    runtime.streamCursor[paneId]++;
    await wrapper.vm.$nextTick();
    complete();
    await wrapper.vm.$nextTick();
    expect(h.output.mock.calls.map(([text]) => text)).toEqual([first, first, "C"]);
    emitWheel(wrapper, -120);
    h.keyHandler!(keyEvent("/", { ctrl: true }));
    expect(h.scrollToBottom).toHaveBeenCalledTimes(1);
    h.dataHandler!("y");
    expect(h.writeSession.mock.calls).toEqual(
      ["x", "\x1b[?1007;0$y", "\x1f", "y"].map(text => ["sid-1", Array.from(new TextEncoder().encode(text))]),
    );
    wrapper.unmount();
  });

  it("offers recovery in the failed pane and only closes the tab on request", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    h.output.mockImplementation(() => { throw new Error("parser"); });
    emitStream(runtime, paneId, new TextEncoder().encode("task-1"));
    await wrapper.vm.$nextTick();
    const alert = wrapper.get('[role="alert"]');
    expect(alert.text()).toContain("终端显示恢复失败");
    const actions = alert.findAll("button");
    expect(actions.map(button => button.text())).toEqual(["重新加载终端", "复制诊断信息", "关闭标签"]);
    expect(closeSession).not.toHaveBeenCalled();
    await actions[2].trigger("click");
    expect(closeSession).toHaveBeenCalledExactlyOnceWith("sid-1");
    expect(runtime.tabs).toHaveLength(0);
    wrapper.unmount();
  });

  it("retries once per click, then resumes input and live output without repeating a query", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    const first = "task-1\x1b[?1007$p";
    h.output.mockImplementation(() => { throw new Error("parser"); });
    emitStream(runtime, paneId, new TextEncoder().encode(first));
    await wrapper.vm.$nextTick();
    const retry = wrapper.get('[role="alert"] button');
    await retry.trigger("click");
    vi.advanceTimersByTime(60_000);
    expect(h.output).toHaveBeenCalledTimes(3);
    const stale = h.dataHandler!;
    runtime.paneStreams[paneId].push(btoa("task-2"));
    runtime.streamCursor[paneId]++;
    await wrapper.vm.$nextTick();
    h.output.mockImplementation((_text, done) => done());
    await retry.trigger("click");
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect(h.output.mock.calls.map(([text]) => text)).toEqual([first, first, first, first, "task-2"]);
    stale("ignored");
    h.dataHandler!("x");
    expect(h.writeSession.mock.calls).toEqual(
      ["\x1b[?1007;0$y", "x"].map(text => ["sid-1", Array.from(new TextEncoder().encode(text))]),
    );
    expect(openSession).not.toHaveBeenCalled();
    expect(closeSession).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it.each(["dom", "webgl"])("copies only failure category, app version and actual %s renderer", async renderer => {
    if (renderer === "dom") {
      // Force WebGL fallback on both the initial view and the automatic retry.
      const fail = () => { throw new Error("WebGL unavailable"); };
      h.webglInit.mockImplementationOnce(fail).mockImplementationOnce(fail);
    }
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    h.output.mockImplementation(() => { throw new Error("C:/Users/example/mock"); });
    emitStream(runtime, paneId, new TextEncoder().encode("token=FAKE_SECRET"));
    await wrapper.vm.$nextTick();
    const copy = wrapper.get('[role="alert"]').findAll("button")[1];
    await copy.trigger("click");
    expect(writeText).toHaveBeenCalledExactlyOnceWith(
      JSON.stringify({ error: "write-error", version: "2.2.2-preview.99", renderer }),
    );
    await wrapper.vm.$nextTick();
    expect(wrapper.text()).toContain("诊断信息已复制");
    vi.mocked(writeText).mockRejectedValueOnce(new Error("C:/Users/example/mock"));
    await copy.trigger("click");
    await wrapper.vm.$nextTick();
    expect(wrapper.text()).toContain("复制失败");
    expect(wrapper.text()).not.toContain("example");
    wrapper.unmount();
  });

  it("only times out pending writes, attempts one recovery, and ignores late callbacks on failure", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    vi.advanceTimersByTime(60_000);
    expect(h.disposed).not.toHaveBeenCalled();
    const late: Array<() => void> = [];
    h.output.mockImplementation((_text, done) => { late.push(done); });
    emitStream(runtime, paneId, new TextEncoder().encode("task-1"));
    await wrapper.vm.$nextTick();
    vi.advanceTimersByTime(60_000);
    await wrapper.vm.$nextTick();
    expect(wrapper.attributes("data-display-failure")).toBe("write-timeout");
    late.forEach(done => done());
    runtime.paneStreams[paneId].push(btoa("task-2"));
    runtime.streamCursor[paneId]++;
    await wrapper.vm.$nextTick();
    vi.advanceTimersByTime(60_000);
    expect(h.output).toHaveBeenCalledTimes(2);
    expect(openSession).not.toHaveBeenCalled();
    expect(closeSession).not.toHaveBeenCalled();
    expect(runtime.tabs[0].panes[paneId].sessionId).toBe("sid-1");
    wrapper.unmount();
  });

  it("stops after a repeated repaint failure and leaves the second terminal interactive", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime } = await mountRunningTerminal();
    const tab = bareTab("t2");
    tab.panes.t2.sessionState = "running";
    tab.panes.t2.sessionId = "sid-2";
    runtime.tabs.push(tab);
    const second = mount(Terminal, {
      props: { tabId: "t2", paneId: "t2" },
      global: { plugins: [i18n] },
    });
    const otherData = h.dataHandler!;
    const fail = () => { throw new Error("renderer"); };
    h.refresh.mockImplementationOnce(fail).mockImplementationOnce(fail);
    window.dispatchEvent(new Event("focus"));
    await wrapper.vm.$nextTick();
    expect(wrapper.attributes("data-display-failure")).toBe("rebuild-error");
    expect(second.attributes("data-display-failure")).toBeUndefined();
    otherData("z");
    expect(h.writeSession).toHaveBeenCalledWith("sid-2", [122]);
    emitStream(runtime, "t2", new TextEncoder().encode("second"));
    await second.vm.$nextTick();
    expect(h.output).toHaveBeenCalledWith("second", expect.any(Function));
    expect(h.disposed).toHaveBeenCalledTimes(1);
    second.unmount();
    wrapper.unmount();
  });

  it("replies once to a live query queued behind a timed-out write and cancels deadlines on unmount", async () => {
    vi.useFakeTimers();
    const { wrapper, runtime, paneId } = await mountRunningTerminal();
    let late!: () => void;
    h.output.mockImplementationOnce((_text, done) => { late = done; });
    emitStream(runtime, paneId, new TextEncoder().encode("A"));
    await wrapper.vm.$nextTick();
    const query = "B\x1b[?1007$p";
    runtime.paneStreams[paneId].push(btoa(query));
    runtime.streamCursor[paneId]++;
    await wrapper.vm.$nextTick();
    vi.advanceTimersByTime(60_000);
    late();
    expect(h.output.mock.calls.map(([text]) => text)).toEqual(["A", "A", query]);
    expect(h.writeSession).toHaveBeenCalledTimes(1);
    expect(h.writeSession).toHaveBeenCalledWith("sid-1", Array.from(new TextEncoder().encode("\x1b[?1007;0$y")));
    expect(wrapper.attributes("data-display-failure")).toBeUndefined();
    h.output.mockImplementationOnce(() => {});
    runtime.paneStreams[paneId].push(btoa("C"));
    runtime.streamCursor[paneId]++;
    await wrapper.vm.$nextTick();
    wrapper.unmount();
    vi.advanceTimersByTime(60_000);
    expect(h.output).toHaveBeenCalledTimes(4);
    expect(h.disposed).toHaveBeenCalledTimes(2);
  });
});
