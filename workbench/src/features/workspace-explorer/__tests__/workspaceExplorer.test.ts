/**
 * Stage 3 (3f, A-WX05-1): Explorer keyboard/APG tree behavior.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import WorkspaceExplorer from "../WorkspaceExplorer.vue";

vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn().mockResolvedValue(() => {}) }));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => ({
  writeText: vi.fn().mockResolvedValue(undefined),
}));
vi.mock("../../../lib/ipc", () => ({
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  workspaceList: vi.fn(async (_ws: string, dir: string) => ({
    schema_version: 1,
    nodes:
      dir === ""
        ? [
            { relative_path: "src", name: "src", kind: "dir", expandable: true, artifact_badges: [], change_state: "unknown" },
            { relative_path: "a.md", name: "a.md", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ]
        : [
            { relative_path: "src/main.ts", name: "main.ts", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ],
    next_cursor: null,
    truncated: false,
  })),
  workspaceOpen: vi.fn().mockResolvedValue(undefined),
  workspaceCreateFile: vi.fn().mockResolvedValue({
    schema_version: 1,
    operation: "create_file",
    relative_path: "new.md",
    kind: "file",
  }),
  workspaceCreateDir: vi.fn().mockResolvedValue({
    schema_version: 1,
    operation: "create_dir",
    relative_path: "newdir",
    kind: "dir",
  }),
  workspaceCopyEntriesToSystemClipboard: vi.fn().mockResolvedValue({ schema_version: 1, count: 1, explorer_compatible: false }),
  workspacePasteSystemClipboard: vi.fn().mockResolvedValue({ schema_version: 1, operation: "paste", results: [], failures: [] }),
  workspaceDeleteEntry: vi.fn().mockResolvedValue({ schema_version: 1, operation: "delete", relative_path: "a.md", kind: "file" }),
  workspacePasteEntries: vi.fn().mockResolvedValue({ schema_version: 1, operation: "copy", results: [], failures: [] }),
  workspaceCopyEntry: vi.fn().mockResolvedValue({
    schema_version: 1,
    operation: "copy",
    relative_path: "src/a.md",
    kind: "file",
  }),
  workspaceRename: vi.fn().mockResolvedValue({
    schema_version: 1,
    operation: "rename",
    relative_path: "renamed.md",
    kind: "file",
  }),
  workspaceReveal: vi.fn().mockResolvedValue(undefined),
  workspaceCopyPath: vi.fn().mockResolvedValue({ relative_path: "a.md", absolute_path: "/ws/a.md" }),
  workspaceWatchStart: vi.fn().mockResolvedValue(undefined),
  workspaceWatchStop: vi.fn().mockResolvedValue(undefined),
  workspaceRescan: vi.fn().mockResolvedValue(undefined),
  artifactList: vi.fn().mockResolvedValue({ schema_version: 1, artifacts: [], next_cursor: null }),
  artifactInspect: vi.fn(),
  artifactRefresh: vi.fn(),
  // v2.1.8 T4: the store module imports these at top level.
  conversationList: vi.fn(async () => ({ schema_version: 1, conversations: [] })),
  conversationPreflight: vi.fn(async () => ({ conversation_id: "", agent: "" })),
  conversationDelete: vi.fn(async () => ({ deleted: true, conversation_id: "", agent: "" })),
}));

async function setup() {
  const pinia = createPinia();
  setActivePinia(pinia);
  const runtime = useRuntimeStore();
  runtime.workspace = "/ws";
  const explorer = useWorkspaceExplorerStore();
  explorer.setWorkspace("/ws");
  await explorer.loadDir(""); // pre-populate the tree so rows exist at mount
  return { runtime, explorer };
}

beforeEach(() => {
  i18n.global.locale.value = "zh-CN";
  // The ipc module mock is created once per file; without clearing, call
  // counts leak across tests and `not.toHaveBeenCalled` asserts on history.
  vi.clearAllMocks();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("remote workspace initial load race (b14)", () => {
  it("refreshes the root even when App's watcher pre-set explorer.workspace", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const runtime = useRuntimeStore();
    const explorer = useWorkspaceExplorerStore();
    const { workspaceList } = await import("../../../lib/ipc");
    vi.mocked(workspaceList).mockClear();

    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await flushPromises(); // mounted before runtime.workspace became available
    expect(workspaceList).not.toHaveBeenCalled();

    // App's watcher wins first and pre-sets the same workspace...
    explorer.setWorkspace("C:/remote/ws");
    // ...then this component's own watcher receives the runtime transition.
    runtime.workspace = "C:/remote/ws";
    await flushPromises();

    expect(workspaceList).toHaveBeenCalledWith("C:/remote/ws", "", null);
    expect(wrapper.findAll("[role=treeitem]").length).toBeGreaterThan(0);
    wrapper.unmount();
  });
});

describe("WorkspaceExplorer keyboard (3f, A-WX05-1)", () => {
  it("ArrowDown/ArrowUp move roving focus; Enter activates a file", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const tree = wrapper.find("[role=tree]");
    const rows = wrapper.findAll("[role=treeitem]");
    expect(rows.length).toBe(2);

    await tree.trigger("keydown", { key: "ArrowDown" });
    expect(rows[0].attributes("tabindex")).toBe("0");
    await tree.trigger("keydown", { key: "ArrowDown" });
    expect(rows[1].attributes("tabindex")).toBe("0");
    await tree.trigger("keydown", { key: "ArrowUp" });
    expect(rows[0].attributes("tabindex")).toBe("0");

    // Enter activates the focused node (dir toggles expand -> loads children).
    await tree.trigger("keydown", { key: "ArrowDown" }); // focus a.md
    await tree.trigger("keydown", { key: "Enter" });
    // Stage 11 (D11-01/19): Enter opens the file; it no longer previews.
    const { workspaceOpen } = await import("../../../lib/ipc");
    expect(workspaceOpen).toHaveBeenCalledWith("/ws", "a.md");
    
    wrapper.unmount();
  });

  it("Escape closes the context menu", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const tree = wrapper.find("[role=tree]");
    await tree.trigger("keydown", { key: "ArrowDown" });
    await tree.trigger("keydown", { key: "F10", shiftKey: true });
    expect(wrapper.find("[role=menu]").exists()).toBe(true);
    await tree.trigger("keydown", { key: "Escape" });
    expect(wrapper.find("[role=menu]").exists()).toBe(false);
    wrapper.unmount();
  });

  it("mouse right-click opens the context menu at the pointer", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    expect(rows.length).toBe(2);

    // jsdom has no real layout: stub the viewport so the clamp stays positive.
    Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
    await rows[0].trigger("contextmenu", { clientX: 1100, clientY: 300 });

    const menu = wrapper.find("[role=menu]");
    expect(menu.exists()).toBe(true);
    // Clamped into the viewport (drawer sits at the right edge); Stage 11
    // widened the menu to 200px, so the clamp is 1000 now.
    expect(menu.attributes("style")).toContain("left: 1000px");
    expect(menu.attributes("style")).toContain("top: 300px");
    wrapper.unmount();
  });

  it("divides pointer coords by the app CSS zoom (font_scale != 1)", async () => {
    // Regression (2026-08-16): the app chrome applies `zoom: 1.35` when
    // ui.font_scale is raised. Under a non-1 zoom, `position: fixed` resolves
    // against the zoomed ancestor, so clientX must be divided by the zoom or
    // the menu lands at clientX * 1.35 (off the viewport) and never shows.
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const app = document.createElement("div");
    app.className = "app";
    document.body.appendChild(app);
    // Simulate zoom 1.35: rect is 1.35x the offsetWidth.
    Object.defineProperty(app, "offsetWidth", { value: 800, configurable: true });
    Object.defineProperty(app, "getBoundingClientRect", {
      value: () => ({ width: 1080 }),
      configurable: true,
    });
    Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });

    const rows = wrapper.findAll("[role=treeitem]");
    await rows[0].trigger("contextmenu", { clientX: 540, clientY: 405 });

    const menu = wrapper.find("[role=menu]");
    expect(menu.exists()).toBe(true);
    // 540 / 1.35 = 400px in the menu's local space.
    expect(menu.attributes("style")).toContain("left: 400px");
    expect(menu.attributes("style")).toContain("top: 300px");
    app.remove();
    wrapper.unmount();
  });

  it("clicking the backdrop closes the menu", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[0].trigger("contextmenu", { clientX: 100, clientY: 100 });
    expect(wrapper.find("[role=menu]").exists()).toBe(true);
    await wrapper.find(".explorer-menu-backdrop").trigger("mousedown");
    expect(wrapper.find("[role=menu]").exists()).toBe(false);
    wrapper.unmount();
  });
});

describe("WorkspaceExplorer changes panel (WX-04, T6 flat)", () => {
  async function mountChanges() {
    const { explorer } = await setup();
    // P2-3 手测 r1#2: the text tabs are gone (the activity rail owns
    // switching) — land on the panel via the store, exactly what the rail
    // click does.
    explorer.activeKind = "artifacts";
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await new Promise((resolve) => setTimeout(resolve, 10));
    return wrapper;
  }

  it("change rows have no open/reveal buttons; dblclick opens and right-click shows the menu", async () => {
    const { workspaceOpen } = await import("../../../lib/ipc");
    const wrapper = await mountChanges();
    const explorer = useWorkspaceExplorerStore();
    explorer.handleWorkspaceChanges([
      { relative_path: "reports/result.md", change_type: "created", kind: "file", revision: 1 },
    ]);
    await flushPromises();

    const row = wrapper.find(".change-row");
    expect(row.exists()).toBe(true);
    // No Open / Reveal / Copy buttons in the changes panel.
    expect(wrapper.findAll(".change-row .explorer-mini").length).toBe(0);
    // The projection tree lists the "reports" directory first; expand it,
    // then double-click the leaf to open (D-11: single-click only selects;
    // git rows open a read-only diff instead).
    await row.trigger("click");
    const leaf = wrapper
      .findAll(".change-row")
      .find((r) => r.text().includes("result.md"))!;
    await leaf.trigger("dblclick");
    expect(workspaceOpen).toHaveBeenCalledWith("/ws", "reports/result.md");
    // Right-click opens the shared context menu.
    Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
    const leafRow = wrapper
      .findAll(".change-row")
      .find((r) => r.text().includes("result.md"))!;
    await leafRow.trigger("contextmenu", { clientX: 300, clientY: 300 });
    expect(wrapper.find("[role=menu]").exists()).toBe(true);
    wrapper.unmount();
  });

  it("shows the workspace-relative path when basenames collide", async () => {
    const wrapper = await mountChanges();
    const explorer = useWorkspaceExplorerStore();
    explorer.handleWorkspaceChanges([
      { relative_path: "a/result.md", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "b/result.md", change_type: "created", kind: "file", revision: 2 },
    ]);
    await flushPromises();

    const names = wrapper.findAll(".change-row .explorer-name").map((n) => n.text());
    // The projection tree disambiguates by parent directory grouping.
    expect(names).toEqual(["a", "b"]);
    wrapper.unmount();
  });

  it("expanding a directory row reveals its changed file", async () => {
    const wrapper = await mountChanges();
    const explorer = useWorkspaceExplorerStore();
    explorer.handleWorkspaceChanges([
      { relative_path: "a/result.md", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "b/result.md", change_type: "modified", kind: "file", revision: 2 },
    ]);
    await flushPromises();

    const dirRow = wrapper.findAll(".change-row").find((r) => r.text().includes("a"));
    expect(dirRow).toBeDefined();
    await dirRow!.trigger("click"); // expands
    await flushPromises();
    const names = wrapper.findAll(".change-row .explorer-name").map((n) => n.text());
    expect(names).toContain("result.md");
    wrapper.unmount();
  });

  it("empty state when nothing changed yet", async () => {
    const wrapper = await mountChanges();
    expect(wrapper.findAll(".change-row")).toHaveLength(0);
    expect(wrapper.text()).toContain("Agent 产出的交付物与文件变更会显示在这里");
    wrapper.unmount();
  });
});

/** Stage 11 (11c): single-click select / double-click open semantics (D11-01). */
describe("WorkspaceExplorer activation semantics (11c)", () => {
  it("single-click selects a file without previewing; double-click opens it", async () => {
    const { workspaceOpen } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");

    await rows[1].trigger("click"); // a.md (file)
    expect(rows[1].attributes("aria-selected")).toBe("true");
    

    await rows[1].trigger("dblclick");
    expect(workspaceOpen).toHaveBeenCalledWith("/ws", "a.md");
    wrapper.unmount();
  });

  it("directory single-click still toggles expansion", async () => {
    await setup();
    const explorer = useWorkspaceExplorerStore();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    expect(explorer.isExpanded("src")).toBe(false);
    await rows[0].trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(explorer.isExpanded("src")).toBe(true);
    wrapper.unmount();
  });

  it("Space selects the focused node without activating it", async () => {
    const { workspaceOpen } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const tree = wrapper.find("[role=tree]");
    await tree.trigger("keydown", { key: "ArrowDown" }); // focus src
    await tree.trigger("keydown", { key: " " });
    const rows = wrapper.findAll("[role=treeitem]");
    expect(rows[0].attributes("aria-selected")).toBe("true");
    expect(workspaceOpen).not.toHaveBeenCalled();
    wrapper.unmount();
  });
});

/** 2.2.0 b5 (D-4): the sidebar toolbar keeps ONLY refresh + collapse. */
describe("WorkspaceExplorer toolbar (2.2.0 b5)", () => {
  it("offers only refresh and collapse (no new-file/new-folder)", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const buttons = wrapper.findAll(".explorer-actions button");
    expect(buttons.length).toBe(2);
    expect(buttons.map((b) => b.attributes("aria-label"))).toEqual([
      "刷新",
      "折叠资源管理器",
    ]);
    wrapper.unmount();
  });

  it("refresh stays disabled without a workspace; collapse always enabled", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    // Fresh runtime store: workspace defaults to "" (no workspace chosen).
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const buttons = wrapper.findAll(".explorer-actions button");
    expect(buttons.length).toBe(2);
    expect(buttons[0].attributes("aria-label")).toBe("刷新");
    expect(buttons[0].attributes("disabled")).toBeDefined();
    expect(buttons[1].attributes("aria-label")).toBe("折叠资源管理器");
    expect(buttons[1].attributes("disabled")).toBeUndefined();
    wrapper.unmount();
  });

  it("refresh re-lists the current file panel", async () => {
    const { workspaceList } = await import("../../../lib/ipc");
    const { explorer } = await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await flushPromises();
    vi.mocked(workspaceList).mockClear();
    explorer.activeKind = "explorer";
    await wrapper.findAll(".explorer-actions button")[0].trigger("click");
    await flushPromises();
    expect(workspaceList).toHaveBeenCalledWith("/ws", "", null);
    wrapper.unmount();
  });

  it("refresh targets Work Records when that panel is active", async () => {
    const { conversationList } = await import("../../../lib/ipc");
    const { explorer } = await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await flushPromises();
    explorer.activeKind = "work-records";
    vi.mocked(conversationList).mockClear();
    await wrapper.findAll(".explorer-actions button")[0].trigger("click");
    await flushPromises();
    expect(conversationList).toHaveBeenCalledWith("/ws");
    wrapper.unmount();
  });

  it.each([
    ["zh-CN", "刷新供应商列表"],
    ["en-US", "Refresh the provider list"],
  ] as const)("refresh targets the Providers pane in %s", async (locale, label) => {
    const { explorer } = await setup();
    i18n.global.locale.value = locale;
    const refresh = vi.fn();
    const wrapper = mount(WorkspaceExplorer, {
      global: {
        plugins: [i18n],
        stubs: { CcSwitchUiTab: { template: "<div />", methods: { refresh } } },
      },
    });
    await flushPromises();
    explorer.activeKind = "providers";
    await flushPromises();
    const button = wrapper.findAll(".explorer-actions button")[0];
    expect(button.attributes("title")).toBe(label);
    expect(button.attributes("aria-label")).toBe(label);
    await button.trigger("click");
    await flushPromises();
    expect(refresh).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });
});

/** Stage 11 (11c): target-aware context menus (03 §3). */
describe("WorkspaceExplorer context menus (11c)", () => {
  function stubViewport() {
    Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
  }

  async function openRowMenu(wrapper: ReturnType<typeof mount>, rowIndex: number) {
    stubViewport();
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[rowIndex].trigger("contextmenu", { clientX: 300, clientY: 300 });
    return wrapper.find("[role=menu]");
  }

  it("blank-area right-click opens the root menu; paste is disabled with a reason", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    stubViewport();
    await wrapper.find(".explorer-body").trigger("contextmenu", { clientX: 300, clientY: 300 });
    const menu = wrapper.find("[role=menu]");
    expect(menu.exists()).toBe(true);
    const ids = menu.findAll("button").map((b) => b.attributes("data-action"));
    expect(ids).toEqual(["new-file", "new-folder", "paste", "refresh"]);
    const paste = menu.find('[data-action="paste"]');
    expect(paste.attributes("disabled")).toBeDefined();
    expect(paste.attributes("title")).toBe("没有可粘贴的文件");
    wrapper.unmount();
  });

  it("dir row menu shows dir-target actions", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const menu = await openRowMenu(wrapper, 0); // src
    const ids = menu.findAll("button").map((b) => b.attributes("data-action"));
    expect(ids).toEqual([
      "toggle",
      "reveal",
      "new-file",
      "new-folder",
      "paste",
      "copy-entry",
      "rename",
      "move",
      "delete",
      "refresh",
    ]);
    wrapper.unmount();
  });

  it("file row menu shows file-target actions", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const menu = await openRowMenu(wrapper, 1); // a.md
    const ids = menu.findAll("button").map((b) => b.attributes("data-action"));
    expect(ids).toEqual(["open", "reveal", "copy-entry", "copy-path", "paste", "delete", "rename", "move"]);
    wrapper.unmount();
  });

  it("copy-file fills the in-app clipboard and never writes the system clipboard", async () => {
    const { writeText } = await import("@tauri-apps/plugin-clipboard-manager");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await wrapper.findAll("[role=treeitem]")[1].trigger("contextmenu");
    await wrapper.find('[data-action="copy-entry"]').trigger("click");
    const explorer = useWorkspaceExplorerStore();
    expect(explorer.clipboard).toMatchObject({
      workspace: "/ws",
      explorerCompatible: false,
      entries: [{ relativePath: "a.md", kind: "file" }],
    });
    expect(writeText).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("copy-path still writes the system text clipboard", async () => {
    const { writeText } = await import("@tauri-apps/plugin-clipboard-manager");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const menu = await openRowMenu(wrapper, 1);
    await menu.find('[data-action="copy-path"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(writeText).toHaveBeenCalledWith("/ws/a.md");
    wrapper.unmount();
  });

  it("paste copies the clipboard entry into the target dir and reports success", async () => {
    const { workspacePasteEntries } = await import("../../../lib/ipc");
    vi.mocked(workspacePasteEntries).mockResolvedValueOnce({
      schema_version: 1,
      operation: "copy",
      results: [{ schema_version: 1, operation: "copy", relative_path: "src/a.md", kind: "file" }],
      failures: [],
    });
    await setup();
    const explorer = useWorkspaceExplorerStore();
    explorer.clipboard = { workspace: "/ws", entries: [{ relativePath: "a.md", kind: "file" }], generation: 1, explorerCompatible: false };
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const menu = await openRowMenu(wrapper, 0); // src dir target
    await menu.find('[data-action="paste"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(workspacePasteEntries).toHaveBeenCalledWith("/ws", ["a.md"], "src");
    const status = wrapper.find(".explorer-status");
    expect(status.exists()).toBe(true);
    expect(status.text()).toContain("已粘贴 1");
    wrapper.unmount();
  });
});

/** Stage 11 (11c): inline create/rename name input (D11-06). */
describe("WorkspaceExplorer inline naming (11c)", () => {
  function stubViewport() {
    Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
    Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
  }

  async function startRename(wrapper: ReturnType<typeof mount>) {
    stubViewport();
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[1].trigger("contextmenu", { clientX: 300, clientY: 300 }); // a.md
    await wrapper.find('[data-action="rename"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    return wrapper.find("[data-testid=name-input]");
  }

  it("rename commits via workspaceRename and closes the input", async () => {
    const { workspaceRename } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const input = await startRename(wrapper);
    expect((input.element as HTMLInputElement).value).toBe("a.md");
    await input.setValue("b.md");
    await input.trigger("keydown.enter");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(workspaceRename).toHaveBeenCalledWith("/ws", "a.md", "b.md");
    expect(wrapper.find("[data-testid=name-input]").exists()).toBe(false);
    wrapper.unmount();
  });

  it("Enter inside the rename input does not leak to the tree (open)", async () => {
    // 手测回归 1: renaming a focused row and pressing Enter ALSO bubbled to
    // the tree handler, which opened the OLD path and errored. The input now
    // stops propagation and the tree handler ignores input-originated keys.
    const { workspaceOpen, workspaceRename } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[1].trigger("focus"); // roving focus on the row being renamed
    stubViewport();
    await rows[1].trigger("contextmenu", { clientX: 300, clientY: 300 }); // a.md
    await wrapper.find('[data-action="rename"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    const input = wrapper.find("[data-testid=name-input]");
    await input.setValue("b.md");
    await input.trigger("keydown.enter");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(workspaceRename).toHaveBeenCalledWith("/ws", "a.md", "b.md");
    expect(workspaceOpen).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("rename conflict keeps the input open with the stable error", async () => {
    const { workspaceRename } = await import("../../../lib/ipc");
    vi.mocked(workspaceRename).mockRejectedValueOnce({
      code: "WB_ERR_WORKSPACE_CONFLICT",
      message: "target exists",
    });
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    let input = await startRename(wrapper);
    await input.setValue("b.md");
    await input.trigger("keydown.enter");
    await new Promise((resolve) => setTimeout(resolve, 10));
    // Input survives with the localized conflict message next to it.
    input = wrapper.find("[data-testid=name-input]");
    expect(input.exists()).toBe(true);
    const error = wrapper.find(".name-error");
    expect(error.exists()).toBe(true);
    expect(error.text()).toBe("同名文件已存在，未覆盖");
    wrapper.unmount();
  });

  it("Escape cancels the rename and restores the plain row", async () => {
    const { workspaceRename } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const input = await startRename(wrapper);
    await input.trigger("keydown.esc");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(wrapper.find("[data-testid=name-input]").exists()).toBe(false);
    expect(workspaceRename).not.toHaveBeenCalled();
    // The row still shows the original name.
    const rows = wrapper.findAll("[role=treeitem]");
    expect(rows[1].text()).toContain("a.md");
    wrapper.unmount();
  });

  it("create input rejects invalid names instantly without calling IPC", async () => {
    const { workspaceCreateFile } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    stubViewport();
    await wrapper.find(".explorer-body").trigger("contextmenu", { clientX: 300, clientY: 300 });
    await wrapper.find('[data-action="new-file"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    const input = wrapper.find("[data-testid=name-input]");
    expect(input.exists()).toBe(true);

    await input.setValue("a/b");
    await input.trigger("keydown.enter");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(wrapper.find(".name-error").text()).toBe("名称不能包含 / 或 \\");
    expect(workspaceCreateFile).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("blur commits a valid create name", async () => {
    const { workspaceCreateFile } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    stubViewport();
    // 2.2.0 b5: creation stays on the root context menu (toolbar button removed).
    await wrapper.find(".explorer-body").trigger("contextmenu", { clientX: 300, clientY: 300 });
    await wrapper.find('[data-action="new-file"]').trigger("click");
    await new Promise((resolve) => setTimeout(resolve, 10));
    const input = wrapper.find("[data-testid=name-input]");
    await input.setValue("blurred.md");
    await input.trigger("blur");
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(workspaceCreateFile).toHaveBeenCalledWith("/ws", "", "blurred.md");
    wrapper.unmount();
  });
});

/** Stage 11 (11d): drag payload + type icons (D11-09/10). */
describe("WorkspaceExplorer drag & icons (11d)", () => {
  function pointer(target: EventTarget, type: string, x: number) {
    const event = new Event(type, { bubbles: true });
    Object.assign(event, { button: 0, pointerId: 1, clientX: x, clientY: 20 });
    target.dispatchEvent(event);
  }

  it("moves a single entry on pointer release when native drag is unavailable", async () => {
    const { explorer } = await setup();
    const move = vi.spyOn(explorer, "moveEntry").mockResolvedValue(undefined);
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    Object.defineProperty(document, "elementFromPoint", { configurable: true, value: () => rows[0].element });
    pointer(rows[1].element, "pointerdown", 10);
    pointer(window, "pointermove", 40);
    expect(move).not.toHaveBeenCalled();
    pointer(window, "pointerup", 40);
    await flushPromises();
    expect(move).toHaveBeenCalledExactlyOnceWith("a.md", "src");
    wrapper.unmount();
    Reflect.deleteProperty(document, "elementFromPoint");
  });

  it("does not move on a click, cancellation, or release outside the tree", async () => {
    const { explorer } = await setup();
    const move = vi.spyOn(explorer, "moveEntry").mockResolvedValue(undefined);
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    const hit = vi.fn((): Element | null => rows[0].element);
    Object.defineProperty(document, "elementFromPoint", { configurable: true, value: hit });
    pointer(rows[1].element, "pointerdown", 10);
    pointer(window, "pointerup", 11);
    pointer(rows[1].element, "pointerdown", 10);
    pointer(window, "pointermove", 40);
    pointer(window, "pointercancel", 40);
    pointer(window, "pointerup", 40);
    hit.mockReturnValue(null);
    pointer(rows[1].element, "pointerdown", 10);
    pointer(window, "pointermove", 40);
    pointer(window, "pointerup", 40);
    await flushPromises();
    expect(move).not.toHaveBeenCalled();
    wrapper.unmount();
    Reflect.deleteProperty(document, "elementFromPoint");
  });

  it("preserves the terminal drop contract when dragging with pointers", async () => {
    await setup();
    const payload = new Map<string, string>();
    vi.stubGlobal("DataTransfer", class {
      setData(type: string, value: string) { payload.set(type, value); }
    });
    vi.stubGlobal("DragEvent", class extends Event {
      dataTransfer: unknown;
      constructor(type: string, init: DragEventInit) { super(type, init); this.dataTransfer = init.dataTransfer; }
    });
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const terminal = document.createElement("div");
    terminal.className = "terminal";
    const receive = vi.fn();
    terminal.addEventListener("drop", receive);
    Object.defineProperty(document, "elementFromPoint", { configurable: true, value: () => terminal });
    pointer(wrapper.findAll("[role=treeitem]")[1].element, "pointerdown", 10);
    pointer(window, "pointermove", 50);
    pointer(window, "pointerup", 50);
    expect(receive).toHaveBeenCalledTimes(1);
    expect([...payload]).toEqual([["application/x-aisc-workspace-path", "a.md"]]);
    wrapper.unmount();
    Reflect.deleteProperty(document, "elementFromPoint");
  });

  it("file dragstart sets ONLY the controlled relative-path MIME", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    const dt = { setData: vi.fn(), effectAllowed: "", types: [] as string[] };
    await rows[1].trigger("dragstart", { dataTransfer: dt }); // a.md
    expect(dt.setData).toHaveBeenCalledTimes(1);
    expect(dt.setData).toHaveBeenCalledWith("application/x-aisc-workspace-path", "a.md");
    expect(dt.effectAllowed).toBe("copyMove");
    wrapper.unmount();
  });

  it("files and dirs both drag through the controlled MIME", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    expect(rows[0].attributes("draggable")).toBe("true"); // src (dir)
    expect(rows[1].attributes("draggable")).toBe("true"); // a.md (file)
    const dirDt = { setData: vi.fn(), effectAllowed: "", types: [] as string[] };
    const fileDt = { setData: vi.fn(), effectAllowed: "", types: [] as string[] };
    await rows[0].trigger("dragstart", { dataTransfer: dirDt });
    await rows[1].trigger("dragstart", { dataTransfer: fileDt });
    expect(dirDt.setData).toHaveBeenCalledWith("application/x-aisc-workspace-path", "src");
    expect(fileDt.setData).toHaveBeenCalledWith("application/x-aisc-workspace-path", "a.md");
    wrapper.unmount();
  });

  it("every row renders a fixed-size type icon (dirs show open/closed state)", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const icons = wrapper.findAll(".explorer-typeicon");
    expect(icons.length).toBe(2); // one per row, dirs included
    // The twisty column stays dir-only (files render an empty slot).
    const twisties = wrapper.findAll(".explorer-twisty");
    expect(twisties[0].text()).toBe("▸"); // collapsed dir
    expect(twisties[1].text()).toBe("");
    wrapper.unmount();
  });
});

// --- v2.1.8 T4: conversations store (stale-list fix) ---
describe("conversations store (v2.1.8 T4)", () => {
  it("force reload picks up newly created conversations; cached reads do not", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const { conversationList } = await import("../../../lib/ipc");
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    const conv = (id: string) => ({
      conversation_id: id,
      agent: "claude" as const,
      title: `t-${id}`,
      started_at: null,
      last_at: null,
      message_count: 1,
      file_size: 10,
      resumable: true,
    });
    vi.mocked(conversationList).mockResolvedValueOnce({
      schema_version: 1,
      conversations: [conv("a")],
    });
    await explorer.loadConversations();
    expect(explorer.conversations.map((c) => c.conversation_id)).toEqual(["a"]);

    // A new session lands afterwards: a plain (cached) read keeps the old
    // list — this was the 手测 stale symptom.
    vi.mocked(conversationList).mockResolvedValueOnce({
      schema_version: 1,
      conversations: [conv("a"), conv("b")],
    });
    await explorer.loadConversations();
    expect(explorer.conversations).toHaveLength(1);

    // Tab activation / toolbar refresh pass force=true → rescans.
    await explorer.loadConversations(true);
    expect(explorer.conversations.map((c) => c.conversation_id)).toEqual(["a", "b"]);
  });

  it("silent background refresh never flips conversationsLoading but still updates", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const { conversationList } = await import("../../../lib/ipc");
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    const conv = (id: string) => ({
      conversation_id: id,
      agent: "claude" as const,
      title: `t-${id}`,
      started_at: null,
      last_at: null,
      message_count: 1,
      file_size: 10,
      resumable: true,
    });
    let resolve!: (value: Awaited<ReturnType<typeof conversationList>>) => void;
    vi.mocked(conversationList).mockReturnValueOnce(new Promise((r) => { resolve = r; }));
    const pending = explorer.loadConversations(true, true);
    expect(explorer.conversationsLoading).toBe(false);
    resolve({ schema_version: 1, conversations: [conv("fresh")] });
    await pending;
    expect(explorer.conversations.map((c) => c.conversation_id)).toEqual(["fresh"]);
    expect(explorer.conversationsLoading).toBe(false);
  });
});

// --- b6 handtest #2/#4: providers/extensions views must not leak the
// services panel's empty state (bare v-else used to catch unknown kinds) ---

describe("WorkspaceExplorer B6 file management", () => {
  it("ctrl-click selects multiple rows and drags all paths in stable order", async () => {
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[1].trigger("click");
    await rows[0].trigger("click", { ctrlKey: true });
    expect(rows[0].attributes("aria-selected")).toBe("true");
    expect(rows[1].attributes("aria-selected")).toBe("true");
    const dt = { setData: vi.fn(), effectAllowed: "", types: [] as string[] };
    await rows[1].trigger("dragstart", { dataTransfer: dt });
    expect(dt.setData).toHaveBeenCalledWith("application/x-aisc-workspace-path", "src\na.md");
    wrapper.unmount();
  });

  it("copy invokes the native CF_HDROP bridge while retaining app clipboard", async () => {
    const { workspaceCopyEntriesToSystemClipboard } = await import("../../../lib/ipc");
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await wrapper.findAll("[role=treeitem]")[1].trigger("contextmenu");
    await wrapper.find('[data-action="copy-entry"]').trigger("click");
    await flushPromises();
    expect(workspaceCopyEntriesToSystemClipboard).toHaveBeenCalledWith("/ws", ["a.md"]);
    const explorer = useWorkspaceExplorerStore();
    expect(explorer.canPaste()).toBe(true);
    wrapper.unmount();
  });

  it("Delete asks once, deletes every selected entry, and reports partial failures", async () => {
    const { workspaceDeleteEntry } = await import("../../../lib/ipc");
    vi.mocked(workspaceDeleteEntry)
      .mockResolvedValueOnce({ schema_version: 1, operation: "delete", relative_path: "a.md", kind: "file" })
      .mockRejectedValueOnce({ code: "WB_ERR_WORKSPACE_IO", message: "locked" });
    await setup();
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    const rows = wrapper.findAll("[role=treeitem]");
    await rows[1].trigger("click");
    await rows[0].trigger("click", { ctrlKey: true });
    await wrapper.find("[role=tree]").trigger("keydown", { key: "Delete" });
    expect(wrapper.find("[data-testid=explorer-delete-dialog]").exists()).toBe(true);
    await wrapper.find("[data-testid=explorer-delete-confirm]").trigger("click");
    await flushPromises();
    expect(workspaceDeleteEntry).toHaveBeenCalledTimes(2);
    const report = wrapper.find("[data-testid=explorer-batch-report]");
    expect(report.exists()).toBe(true);
    expect(report.text()).toContain("成功 1 项，失败 1 项");
    expect(report.text()).toContain("a.md");
    expect(report.text()).toContain("src");
    wrapper.unmount();
  });
});

describe("WorkspaceExplorer rail views (b6 handtest)", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    i18n.global.locale.value = "zh-CN";
  });

  it("providers view does not render the services empty hint", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "E:/ws";
    explorer.activeKind = "providers";
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await flushPromises();
    expect(wrapper.find("[data-testid=providers-view]").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("暂无已注册服务");
    wrapper.unmount();
  });

  it("extensions view does not render the services empty hint", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "E:/ws";
    explorer.activeKind = "extensions";
    const wrapper = mount(WorkspaceExplorer, { global: { plugins: [i18n] } });
    await flushPromises();
    expect(wrapper.text()).not.toContain("暂无已注册服务");
    wrapper.unmount();
  });
});

