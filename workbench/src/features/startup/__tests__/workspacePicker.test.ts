/**
 * v2.1.7 S2 (⑦⑧): the picker's history UX — the 8-entry cap with inline
 * expand, the moved/deleted click guard (record-only clear), and the
 * forget flow (preview dialog → single-IPC transaction, blocked state
 * disables the destructive button, CAS failure keeps the dialog open).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useWorkspacesStore } from "../../../stores/workspaces";
import { useRuntimeStore } from "../../../stores/runtime";
import { useSettingsStore } from "../../../stores/settings";
import WorkspacePicker from "../WorkspacePicker.vue";
import type { ForgetPreview, WorkbenchHistory } from "../../../types";

const mockIpc = vi.hoisted(() => ({
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  loadHistory: vi.fn(),
  saveHistory: vi.fn().mockResolvedValue(1),
  workspacePathExists: vi.fn(),
  workspaceForgetPreview: vi.fn(),
  workspaceForget: vi.fn(),
  workspaceHistoryRemove: vi.fn().mockResolvedValue(2),
  // v2.1.13 zip-restore
  workspaceImportLifecycle: vi.fn(),
  // F2-B: remote browse + target plumbing
  remoteBrowse: vi.fn(),
  targetGet: vi.fn().mockResolvedValue(null),
  remoteCliInfo: vi.fn(),
  targetSet: vi.fn(),
  targetClear: vi.fn().mockResolvedValue(null),
  // facade wiring (not exercised here, but imported at module load)
  negotiateCapabilities: vi.fn(),
  cliClearPin: vi.fn().mockResolvedValue(undefined),
  listRuntimes: vi.fn().mockResolvedValue({ runtimes: [] }),
  closeSession: vi.fn().mockResolvedValue({}),
  getProviderStatus: vi.fn().mockResolvedValue({}),
  openSession: vi.fn().mockResolvedValue({}),
  writeSession: vi.fn().mockResolvedValue(undefined),
  ackSessionExit: vi.fn().mockResolvedValue("acknowledged"),
  stopRuntime: vi.fn().mockResolvedValue({ state: "stopped" }),
  runtimeInspect: vi.fn().mockResolvedValue({ state: "stopped" }),
  runtimeStatus: vi.fn().mockResolvedValue({ snapshot: { state: "stopped" }, services: null }),
  removeRuntime: vi.fn().mockResolvedValue({ state: "not_found" }),
  leaseClaim: vi.fn().mockResolvedValue({ outcome: "claimed", lease_id: "l", workspace_key: "k" }),
  leaseRelease: vi.fn().mockResolvedValue(true),
  runtimeReconcile: vi.fn().mockResolvedValue({
    schema_version: "aisc.runtime-reconcile/v1", workspace_key: "k",
    classification: "clean", runtime_id: null, can_proceed: true,
    cleanup: { attempted: false, stopped: false, removed: false, registry_pruned: false },
    observed_at: "", error_code: null, technical_detail: null,
  }),
}));

vi.mock("../../../lib/ipc", () => mockIpc);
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

function historyWith(n: number): WorkbenchHistory {
  return {
    schema_version: 2,
    revision: 1,
    workspaces: Array.from({ length: n }, (_, i) => ({
      path: `C:\\ws\\project-${i + 1}`,
      last_used_at: `2026-08-27T00:0${i}:00Z`,
      last_agent: "claude",
      pinned: false,
      runtime: null,
      layout: null,
    })),
  };
}

function mountPicker() {
  return mount(WorkspacePicker, { global: { plugins: [i18n] } });
}

beforeEach(() => {
  setActivePinia(createPinia());
  i18n.global.locale.value = "zh-CN";
});
afterEach(() => vi.clearAllMocks());

it("shows the active CLI diagnosis and lets the user clear an old saved path", async () => {
  const store = useRuntimeStore();
  store.capability = {
    source: "saved", path: "D:/legacy/aisc.exe", serve_protocol: 4,
    version_info: { cli_version: "0.3.2" }, resources: "matched",
    restricted: ["networkConfig"], capabilities: { runtime: "aisc.runtime/v1" },
  } as never;
  const w = mountPicker();
  await flushPromises();
  for (const expected of ["D:/legacy/aisc.exe", "已保存", "0.3.2", "Serve 4", "资源匹配", "aisc.runtime/v1"]) {
    expect(w.text()).toContain(expected);
  }
  mockIpc.negotiateCapabilities.mockResolvedValueOnce({ required_ok: true, source: "sidecar" });
  await w.get('[data-testid="use-bundled-cli"]').trigger("click");
  await flushPromises();
  expect(mockIpc.cliClearPin).toHaveBeenCalled();
  expect(store.capability).toMatchObject({ source: "sidecar" });
  w.unmount();
});

it("labels only the selected peer's restricted operations even at equal versions", async () => {
  useRuntimeStore().capability = { restricted: ["networkConfig"] } as never;
  const w = mountPicker();
  await flushPromises();
  expect(w.text()).toContain("networkConfig");
  expect(w.text()).toContain("只读");
  const settings = useSettingsStore();
  settings.remoteVersions.nas = {
    machine: "nas", remoteVersion: "0.3.2", localVersion: "0.3.2",
    verdict: "equal", serveProtocol: 4, restricted: ["providerConfig"],
  };
  mockIpc.targetSet.mockResolvedValueOnce({ kind: "remote", machine: { name: "nas" } });
  mockIpc.remoteCliInfo.mockResolvedValueOnce(settings.remoteVersions.nas);
  await settings.switchTarget("nas");
  await flushPromises();
  expect(w.text()).toContain("providerConfig");
  expect(w.text()).not.toContain("networkConfig");
  w.unmount();
});

describe("recents cap + inline expand (⑦)", () => {
  it("restores the confirmed image when entering a known directory manually", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.history.workspaces[0].runtime = {
      runtime_id: "previous", image: "aisc:tested", network: "proxy", scope: "project",
    };
    const w = mountPicker();
    await w.get("input.workspace").setValue(ws.history.workspaces[0].path);
    await w.get("input.workspace").trigger("keyup.enter");
    expect(ws.activeRuntime.launch.value.image).toBe("aisc:tested");
    w.unmount();
  });

  it("caps the list at 8 with a show-all toggle, then collapses", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(10);
    ws.historyRevision = 1;
    const w = mountPicker();
    expect(w.findAll(".recent")).toHaveLength(8);
    const expand = w.find(".expand");
    expect(expand.text()).toContain("2");

    await expand.trigger("click");
    expect(w.findAll(".recent")).toHaveLength(10);
    expect(w.find(".expand").text()).toContain("收起");

    await w.find(".expand").trigger("click");
    expect(w.findAll(".recent")).toHaveLength(8);
  });

  it("labels and routes a Windows remote recent by its recorded machine", async () => {
    const ws = useWorkspacesStore();
    ws.history = {
      schema_version: 2,
      revision: 1,
      workspaces: [{
        path: "E:\\test",
        machine_name: "win-test",
        machine_host: "10.147.20.7",
        last_used_at: "2026-10-15T00:00:00Z",
        last_agent: "bash",
        pinned: false,
        runtime: null,
        layout: null,
      }],
    };
    ws.historyRevision = 1;
    const w = mountPicker();
    expect(w.find(".r-machine").text()).toBe("win-test");
    await w.find(".recent").trigger("click");
    await flushPromises();
    expect(mockIpc.targetSet).toHaveBeenCalledWith("win-test", null);
    expect(mockIpc.workspacePathExists).toHaveBeenCalledWith("E:\\test");
  });

  it("routes a legacy SSH-host machine record to its configured profile", async () => {
    const { useSettingsStore } = await import("../../../stores/settings");
    const settings = useSettingsStore();
    settings.doc = {
      ...settings.doc,
      remoteMachines: [{
        name: "win-test", host: "10.147.20.7", user: "admin", port: 22, keyPath: null,
      }],
    } as never;
    const ws = useWorkspacesStore();
    ws.history = {
      schema_version: 2,
      revision: 1,
      workspaces: [{
        path: "E:\\projects",
        machine_name: "admin@10.147.20.7",
        machine_host: "admin@10.147.20.7",
        last_used_at: "2026-10-15T00:00:00Z",
        last_agent: "bash",
        pinned: false,
        runtime: null,
        layout: null,
      }],
    };
    ws.historyRevision = 1;
    const w = mountPicker();
    expect(w.find(".r-machine").text()).toBe("win-test");
    await w.find(".recent").trigger("click");
    await flushPromises();
    expect(mockIpc.targetSet).toHaveBeenCalledWith("win-test", null);
  });

  it("renders all rows without a toggle when history fits the cap", () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(5);
    ws.historyRevision = 1;
    const w = mountPicker();
    expect(w.findAll(".recent")).toHaveLength(5);
    expect(w.find(".expand").exists()).toBe(false);
  });
});

describe("moved/deleted click guard (⑧)", () => {
  it("clears the record AND purges lifecycle files when the purge box is checked (default)", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 1;
    mockIpc.workspacePathExists.mockResolvedValue(false);
    const w = mountPicker();

    await w.find(".recent").trigger("click");
    await flushPromises();
    expect(w.find('[role="dialog"]').exists()).toBe(true);
    expect(w.text()).toContain("已移动或删除");
    // 2.1.11 P1-3 (user ruling): purge is ON by default.
    expect((w.find('.purge input[type="checkbox"]').element as HTMLInputElement).checked).toBe(true);

    mockIpc.loadHistory.mockResolvedValue(historyWith(0));
    await w.findAll(".foot button")[2].trigger("click"); // 清除记录（foot: cancel/export/clear）
    expect(mockIpc.workspaceForget).toHaveBeenCalledWith("C:\\ws\\project-1", null, 1);
    expect(mockIpc.workspaceHistoryRemove).not.toHaveBeenCalled();
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });

  it("clears ONLY the record when the purge box is unchecked", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 1;
    mockIpc.workspacePathExists.mockResolvedValue(false);
    const w = mountPicker();

    await w.find(".recent").trigger("click");
    await flushPromises();
    await w.find('.purge input[type="checkbox"]').setValue(false);

    mockIpc.loadHistory.mockResolvedValue(historyWith(0));
    await w.findAll(".foot button")[2].trigger("click"); // 清除记录
    expect(mockIpc.workspaceHistoryRemove).toHaveBeenCalledWith("C:\\ws\\project-1", null, 1);
    expect(mockIpc.workspaceForget).not.toHaveBeenCalled();
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });

  it("launches preflight directly when the path exists", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 1;
    mockIpc.workspacePathExists.mockResolvedValue(true);
    const w = mountPicker();
    await w.find(".recent").trigger("click");
    await flushPromises();
    expect(mockIpc.workspaceHistoryRemove).not.toHaveBeenCalled();
    // selectRecentWorkspace ran: the input holds the chosen path.
    expect((w.find(".workspace").element as HTMLInputElement).value).toBe("C:\\ws\\project-1");
  });
});

describe("forget flow (⑦)", () => {
  const PREVIEW_OK: ForgetPreview = {
    workspacePath: "C:\\ws\\project-1",
    workspaceKey: "sha256-v1:abc",
    blockedReason: null,
    dataPresent: true,
    categories: ["claude", "toolchain", "other:2"],
    namedVolumes: ["aisc-toolchain-x"],
    warnings: [],
  };

  it("previews, confirms, executes the single IPC and refreshes history", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 3;
    mockIpc.workspaceForgetPreview.mockResolvedValue(PREVIEW_OK);
    mockIpc.workspaceForget.mockResolvedValue({
      workspaceKey: "sha256-v1:abc", historyRemoved: true, dataRemoved: true,
      quarantineLeft: null, namedVolumesKept: [], warnings: [],
    });
    mockIpc.loadHistory.mockResolvedValue(historyWith(0));
    const w = mountPicker();

    await w.find(".kebab").trigger("click");
    await w.find(".ctx-item").trigger("click");
    await flushPromises();
    expect(mockIpc.workspaceForgetPreview).toHaveBeenCalledWith("C:\\ws\\project-1");

    // Dialog shows categories, the kept-volume note and the safety line.
    const dialog = w.find('[role="dialog"]');
    expect(dialog.text()).toContain("持久工具链");
    expect(dialog.text()).toContain("不会被删除");
    expect(dialog.text()).toContain("不会被触碰");

    await w.findAll(".foot button")[2].trigger("click"); // 彻底忘记（foot: cancel/export/confirm）
    await flushPromises();
    expect(mockIpc.workspaceForget).toHaveBeenCalledWith("C:\\ws\\project-1", undefined, 3);
    expect(mockIpc.loadHistory).toHaveBeenCalled();
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });

  it("forwards the recent record's machine identity to the forget IPC (D-2)", async () => {
    const ws = useWorkspacesStore();
    ws.history = {
      schema_version: 2,
      revision: 1,
      workspaces: [{
        path: "/home/dev/ws",
        machine_name: "工位电脑",
        last_used_at: "2026-12-11T00:00:00Z",
        last_agent: "claude",
        pinned: false,
        runtime: null,
        layout: null,
      }],
    };
    ws.historyRevision = 1;
    mockIpc.workspaceForgetPreview.mockResolvedValue({
      ...PREVIEW_OK,
      workspacePath: "/home/dev/ws",
    });
    mockIpc.workspaceForget.mockResolvedValue({
      workspaceKey: "sha256-v1:abc", historyRemoved: true, dataRemoved: true,
      quarantineLeft: null, namedVolumesKept: [], warnings: [],
    });
    mockIpc.loadHistory.mockResolvedValue(historyWith(0));
    const w = mountPicker();

    await w.find(".kebab").trigger("click");
    await w.find(".ctx-item").trigger("click");
    await flushPromises();
    await w.findAll(".foot button")[2].trigger("click"); // 彻底忘记
    await flushPromises();
    // The machine dimension keys the history record and the container labels.
    expect(mockIpc.workspaceForget).toHaveBeenCalledWith("/home/dev/ws", "工位电脑", 1);
  });

  it("disables the destructive button while the workspace is active", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 1;
    mockIpc.workspaceForgetPreview.mockResolvedValue({
      ...PREVIEW_OK, blockedReason: "open-here",
    });
    const w = mountPicker();
    await w.find(".kebab").trigger("click");
    await w.find(".ctx-item").trigger("click");
    await flushPromises();
    const confirmBtn = w.findAll(".foot button")[2];
    expect((confirmBtn.element as HTMLButtonElement).disabled).toBe(true);
    expect(w.text()).toContain("当前窗口");
    expect(mockIpc.workspaceForget).not.toHaveBeenCalled();
  });

  it("keeps the dialog open on a CAS conflict so the user can retry", async () => {
    const ws = useWorkspacesStore();
    ws.history = historyWith(1);
    ws.historyRevision = 1;
    mockIpc.workspaceForgetPreview.mockResolvedValue(PREVIEW_OK);
    mockIpc.workspaceForget.mockRejectedValue(new Error("conflict"));
    mockIpc.loadHistory.mockResolvedValue(historyWith(1));
    const w = mountPicker();
    await w.find(".kebab").trigger("click");
    await w.find(".ctx-item").trigger("click");
    await flushPromises();
    await w.findAll(".foot button")[2].trigger("click");
    await flushPromises();
    expect(w.find('[role="dialog"]').exists()).toBe(true);
    // History was still refreshed so a retry uses the new revision.
    expect(mockIpc.loadHistory).toHaveBeenCalled();
  });
});

describe("F2-B: remote browse dialog (explorer model: click selects, dblclick descends)", () => {
  beforeEach(() => {
    mockIpc.remoteBrowse.mockReset();
    mockIpc.targetGet.mockReset().mockResolvedValue(null);
  });

  async function mountRemote() {
    mockIpc.targetGet.mockResolvedValue({
      machine: { name: "nas", host: "192.168.31.108", user: "tv", port: 22 },
      kind: "remote" as const,
    });
    const w = mountPicker();
    const { useSettingsStore } = await import("../../../stores/settings");
    await useSettingsStore().refreshTarget();
    await flushPromises();
    return w;
  }

  it("click selects (footer previews the child), dblclick descends, choose commits the selection", async () => {
    mockIpc.remoteBrowse.mockResolvedValue({
      cwd: "/home/tv", root: "/home/tv",
      entries: [{ name: "projects", isDir: true }],
    });
    const w = await mountRemote();
    const btn = w.findAll("button").find((b) => b.text() === "选择")!;
    expect(btn.attributes("disabled")).toBeUndefined();
    await btn.trigger("click");
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenCalledWith(undefined, false);
    expect(w.find('[role="dialog"]').exists()).toBe(true);
    // Rust filters files/dotfiles — rows are dirs only, each with a chevron.
    const row = w.find(".browse-item");
    expect(row.text()).toContain("projects");
    expect(row.find(".bi-arrow").exists()).toBe(true);
    // Footer previews the CWD before any selection.
    expect(w.find(".browse-path").text()).toBe("/home/tv");

    // Single click = selection (footer previews the child path).
    await row.trigger("click");
    expect(w.find(".browse-item").classes()).toContain("selected");
    expect(w.find(".browse-path").text()).toBe("/home/tv/projects");

    // Double click = descend (second browse through the same IPC).
    mockIpc.remoteBrowse.mockResolvedValue({
      cwd: "/home/tv/projects", root: "/home/tv",
      entries: [{ name: "aisc-handtest", isDir: true }],
    });
    await row.trigger("dblclick");
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("/home/tv/projects", false);
    expect(w.find(".browse-path").text()).toBe("/home/tv/projects");
    expect(w.find(".browse-item").classes()).not.toContain("selected");

    // Field #4: the hidden toggle refetches the SAME cwd with includeHidden.
    mockIpc.remoteBrowse.mockResolvedValue({
      cwd: "/home/tv/projects", root: "/home/tv",
      entries: [
        { name: ".secret", isDir: true },
        { name: "aisc-handtest", isDir: true },
      ],
    });
    await w.find(".browse-hidden-toggle").trigger("click"); // ◌/● toggle
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("/home/tv/projects", true);

    // Field #5: fuzzy search — a subsequence ("ahd" → aisc-handtest) filters
    // the rows; the dotdir stays out of the ranking until it matches.
    const search = w.find(".browse-search");
    await search.setValue("ahd");
    expect(w.findAll(".browse-item").length).toBe(1);
    expect(w.find(".browse-item").text()).toContain("aisc-handtest");
    await search.setValue("");
    expect(w.findAll(".browse-item").length).toBe(2);

    // Choose with no selection commits the current directory.
    await w.findAll(".browse-actions button")[1]!.trigger("click");
    const input = w.find("input.workspace");
    expect((input.element as HTMLInputElement).value).toBe("/home/tv/projects");
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });

  it("path bar jumps directly to a typed remote path", async () => {
    mockIpc.remoteBrowse
      .mockResolvedValueOnce({
        cwd: "/home/tv", root: "/home/tv",
        entries: [{ name: "projects", isDir: true }],
      })
      .mockResolvedValueOnce({
        cwd: "/opt", root: "/",
        entries: [{ name: "data", isDir: true }],
      });
    const w = await mountRemote();
    await w.findAll("button").find((b) => b.text() === "选择")!.trigger("click");
    await flushPromises();
    // The editable path bar mirrors the current cwd on load…
    expect((w.find(".browse-cwd").element as HTMLInputElement).value).toBe("/home/tv");
    // …and Enter on a typed path jumps straight there (D-3 remote redo).
    await w.find(".browse-cwd").setValue("/opt");
    await w.find(".browse-cwd").trigger("keyup.enter");
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("/opt", false);
    expect(w.find(".browse-path").text()).toBe("/opt");
  });

  it("keyboard nav: arrows select, Enter descends, Backspace climbs, Esc closes", async () => {
    mockIpc.remoteBrowse
      .mockResolvedValueOnce({
        cwd: "/home/tv", root: "/home/tv",
        entries: [{ name: "projects", isDir: true }],
      })
      .mockResolvedValueOnce({
        cwd: "/home/tv/projects", root: "/home/tv",
        entries: [{ name: "aisc", isDir: true }],
      })
      .mockResolvedValueOnce({
        cwd: "/home/tv", root: "/home/tv",
        entries: [{ name: "projects", isDir: true }],
      });
    const w = await mountRemote();
    await w.findAll("button").find((b) => b.text() === "选择")!.trigger("click");
    await flushPromises();

    await w.find(".browse-list").trigger("keydown", { key: "ArrowDown" });
    expect(w.find(".browse-item").classes()).toContain("selected");
    expect(w.find(".browse-path").text()).toBe("/home/tv/projects");

    await w.find(".browse-list").trigger("keydown", { key: "Enter" });
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("/home/tv/projects", false);

    await w.find(".browse-list").trigger("keydown", { key: "Backspace" });
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("/home/tv", false);

    await w.find(".browse-list").trigger("keydown", { key: "Escape" });
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });

  it("switches to another remote drive root", async () => {
    mockIpc.remoteBrowse
      .mockResolvedValueOnce({
        cwd: "C:/Users/admin", root: "C:/", home: "C:/Users/admin",
        roots: [
          { name: "C:", path: "C:/" },
          { name: "D:", path: "D:/" },
        ],
        entries: [{ name: "test-ws", isDir: true }],
      })
      .mockResolvedValueOnce({
        cwd: "D:/", root: "D:/", home: "C:/Users/admin",
        roots: [
          { name: "C:", path: "C:/" },
          { name: "D:", path: "D:/" },
        ],
        entries: [{ name: "Projects", isDir: true }],
      });
    const w = await mountRemote();
    await w.findAll("button").find((b) => b.text() === "选择")!.trigger("click");
    await flushPromises();
    const roots = w.find(".browse-roots");
    expect(roots.exists()).toBe(true);
    await roots.setValue("D:/");
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("D:/", false);
    expect(w.find(".browse-path").text()).toBe("D:/");
    expect(w.find(".browse-item").text()).toContain("Projects");
  });

  it("opens the remote browser for a Windows drive-letter workspace path", async () => {
    mockIpc.remoteBrowse.mockResolvedValue({
      cwd: "C:/Users/admin", root: "C:/Users/admin",
      entries: [{ name: "test-ws", isDir: true }],
    });
    const w = await mountRemote();
    const ws = useWorkspacesStore();
    ws.activeRuntime.workspace.value = "C:\\Users\\admin";
    const btn = w.findAll("button").find((b) => b.text() === "选择")!;
    await btn.trigger("click");
    await flushPromises();
    expect(mockIpc.remoteBrowse).toHaveBeenLastCalledWith("C:\\Users\\admin", false);
    expect(w.find(".browse-path").text()).toBe("C:/Users/admin");
  });

  it("local target: browse keeps the native dialog path (no remote IPC)", async () => {
    const w = mountPicker();
    await flushPromises();
    const btn = w.findAll("button").find((b) => b.text() === "选择")!;
    await btn.trigger("click");
    await flushPromises();
    expect(mockIpc.remoteBrowse).not.toHaveBeenCalled();
    expect(w.find('[role="dialog"]').exists()).toBe(false);
  });
});
