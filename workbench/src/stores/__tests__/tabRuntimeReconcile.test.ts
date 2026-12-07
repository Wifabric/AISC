/**
 * b3: tab running indicator ↔ backend runtimeState reconciliation.
 *
 * The PTY Exit event remains the authoritative terminator. This suite pins the
 * additional contract: an accepted backend observation that says the runtime
 * is not running must converge a still-`running` tab instead of letting the
 * tab-bar indicator outlive the backend, and it must record the mismatch
 * (display state + backend state) for intermittent-stuck collection.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useRuntimeStore } from "../runtime";
import type { RuntimeSnapshot } from "../../types";

const mockIpc = vi.hoisted(() => ({
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  closeSession: vi.fn().mockResolvedValue({ reason: "user_close", exitCode: null }),
  getProviderStatus: vi.fn().mockResolvedValue({}),
  liveSessionConversations: vi.fn().mockResolvedValue({ sessions: [] }),
  conversationList: vi.fn().mockResolvedValue({ schema_version: 1, conversations: [] }),
  loadHistory: vi.fn().mockResolvedValue({ schema_version: 2, revision: 0, workspaces: [] }),
  saveHistory: vi.fn().mockResolvedValue(1),
  negotiateCapabilities: vi.fn(),
  listRuntimes: vi.fn().mockResolvedValue({ runtimes: [] }),
  openSession: vi.fn().mockResolvedValue({}),
  writeSession: vi.fn().mockResolvedValue(undefined),
  ackSessionExit: vi.fn().mockResolvedValue("acknowledged"),
  runtimeStatus: vi.fn().mockResolvedValue({ snapshot: { state: "stopped" }, services: null }),
}));

vi.mock("../../lib/ipc", () => mockIpc);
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

function snap(state: RuntimeSnapshot["state"], observedAt: string): RuntimeSnapshot {
  return {
    runtime_id: "rid",
    state,
    config: { workspace: "/ws", image: "img", network: "direct", scope: "project" },
    owner: "workbench",
    config_fingerprint: "fp",
    container_name: "c",
    container_id: "cid",
    registry_state: "registered",
    observed_at: observedAt,
    stale: false,
  };
}

function tick(): Promise<void> {
  return new Promise((r) => setTimeout(r, 0));
}

async function runningTab() {
  const s = useRuntimeStore();
  s.runtimeState = "running";
  s.runtimeId = "rid";
  s.workspace = "/ws";
  const id = s.createTab("bash")!;
  await tick();
  return { s, id };
}

beforeEach(() => {
  setActivePinia(createPinia());
  vi.clearAllMocks();
  mockIpc.getProviderStatus.mockResolvedValue({});
});

describe("b3 tab running indicator reconciliation", () => {
  it("a stopped backend observation converges a running tab and logs both sides", async () => {
    const { s, id } = await runningTab();
    const tab = s.tabs.find((t) => t.tabId === id)!;
    expect(tab.sessionState).toBe("running");
    expect(tab.panes[tab.activePaneId].exit).toBeNull();

    s.applyRuntimeSnapshot(snap("stopped", "t1"), 1);

    expect(s.runtimeState).toBe("stopped");
    expect(tab.sessionState).toBe("disconnected");
    expect(tab.panes[tab.activePaneId].exit).toEqual({ reason: "transport_error", exitCode: null });
    expect(mockIpc.logUiEvent).toHaveBeenCalledWith(
      "tab_runtime_mismatch",
      "error",
      expect.stringContaining('"display_state":"running"'),
    );
    expect(mockIpc.logUiEvent).toHaveBeenCalledWith(
      "tab_runtime_mismatch",
      "error",
      expect.stringContaining('"backend_runtime_state":"stopped"'),
    );
  });

  it("a running backend observation leaves the running tab untouched", async () => {
    const { s, id } = await runningTab();
    const tab = s.tabs.find((t) => t.tabId === id)!;

    s.applyRuntimeSnapshot(snap("running", "t1"), 1);

    expect(tab.sessionState).toBe("running");
    expect(mockIpc.logUiEvent).not.toHaveBeenCalledWith(
      "tab_runtime_mismatch",
      "error",
      expect.anything(),
    );
  });

  it("does not disturb a PTY normal exit (non-regression)", async () => {
    const { s, id } = await runningTab();
    const tab = s.tabs.find((t) => t.tabId === id)!;

    s.onTabSessionExit(tab.activePaneId, "process_exit", 0);
    expect(tab.sessionState).toBe("exited");

    s.applyRuntimeSnapshot(snap("stopped", "t1"), 1);

    expect(tab.sessionState).toBe("exited");
    expect(tab.panes[tab.activePaneId].exit).toEqual({ reason: "process_exit", exitCode: 0 });
  });
});
