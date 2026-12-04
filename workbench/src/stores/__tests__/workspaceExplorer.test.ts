/**
 * Stage 3 (3c, WX-01): lazy tree + artifact store behavior.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useWorkspaceExplorerStore } from "../workspaceExplorer";
import { useSettingsStore } from "../settings";
import { artifactRefresh, workspaceList } from "../../lib/ipc";

const { notifySpy, eventListeners } = vi.hoisted(() => ({
  notifySpy: vi.fn(),
  eventListeners: new Map<string, (ev: { payload: unknown }) => void>(),
}));
vi.mock("../workRecords", () => ({
  useWorkRecordsStore: () => ({ notifySessionActivity: notifySpy }),
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn(async (name: string, cb: (ev: { payload: unknown }) => void) => {
    eventListeners.set(name, cb);
    return () => {
      eventListeners.delete(name);
    };
  }),
}));
vi.mock("../../lib/ipc", () => ({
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
  artifactList: vi.fn().mockResolvedValue({
    schema_version: 1,
    artifacts: [
      {
        schema_version: 1,
        artifact_id: "aaaaaaaa-0000-4000-8000-000000000001",
        workspace_relative_path: "reports/result.md",
        action: "created",
        kind: "deliverable",
        media_type: "text/markdown",
        label: "报告",
        open_with: "preview",
        producer: { agent: "claude", session_id: "s", runtime_id: "r" },
        state: "present",
        provenance: "manifest",
        recorded_at: "t",
        previous_path: null,
        extra: {},
      },
    ],
    next_cursor: null,
  }),
  artifactInspect: vi.fn(),
  artifactRefresh: vi.fn(),
  loadSettings: vi.fn().mockResolvedValue({
    schemaVersion: 1,
    revision: 0,
    aiscCliPath: null,
    ui: { language: "auto", font_scale: 1.0, theme: "system", explorer_ignore: [], default_tab_agent: "bash" },
    terminal: { font_family: "", font_size: 14, line_height: 1.2, letter_spacing: 0, scrollback: 5000, renderer: "auto", smooth_scroll_duration: 100 },
    window: { remember_geometry: true, close_behavior: "quit", geometry: null },
    issues: [],
    corrupted: false,
    readOnly: false,
  }),
  saveSettings: vi.fn(),
  resetGuiSettings: vi.fn(),
  resolveLocale: vi.fn().mockResolvedValue("en-US"),
}));

beforeEach(() => {
  setActivePinia(createPinia());
  notifySpy.mockReset();
  eventListeners.clear();
});

describe("workspaceExplorer store", () => {
  it("loads root lazily and expands a dir", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    expect(s.rootNodes.map((n) => n.name)).toEqual(["src", "a.md"]);

    await s.toggleDir("src");
    expect(s.isExpanded("src")).toBe(true);
    expect(s.nodeChildren("src")).toHaveLength(1);
    expect(s.nodeChildren("src")[0].name).toBe("main.ts");
  });

  it("toggle collapses an expanded dir", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    await s.toggleDir("src");
    await s.toggleDir("src");
    expect(s.isExpanded("src")).toBe(false);
  });

  it("loads artifacts and exposes filtered getters", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadArtifacts();
    expect(s.artifacts).toHaveLength(1);
    expect(s.artifactDeliverables).toHaveLength(1);
    expect(s.artifactSourceChanges).toHaveLength(0);
  });


  it("switch workspace resets tree", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    expect(s.rootNodes.length).toBeGreaterThan(0);
    s.setWorkspace("/other");
    expect(s.rootNodes).toHaveLength(0);
  });
});

describe("workspaceExplorer mutations (Stage 11, 11c)", () => {
  it("createEntry calls create_file and force-reloads the parent dir", async () => {
    const { workspaceCreateFile, workspaceList } = await import("../../lib/ipc");
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    vi.mocked(workspaceList).mockClear();

    const result = await s.createEntry("src", "made.md", false);
    expect(workspaceCreateFile).toHaveBeenCalledWith("/ws", "src", "made.md");
    expect(result.relative_path).toBe("new.md"); // passthrough of backend result
    // Directed refresh of the affected parent (02 §3). The module mock has
    // no default-parameter sugar, so the store's 3-arg call is what lands.
    expect(workspaceList).toHaveBeenCalledWith("/ws", "src", null);
  });

  it("createEntry forwards backend error codes", async () => {
    const { workspaceCreateFile } = await import("../../lib/ipc");
    vi.mocked(workspaceCreateFile).mockRejectedValueOnce({
      code: "WB_ERR_WORKSPACE_CONFLICT",
      message: "target exists",
    });
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await expect(s.createEntry("", "a.md", false)).rejects.toMatchObject({
      code: "WB_ERR_WORKSPACE_CONFLICT",
    });
  });

  it("multi-entry clipboard writes the controlled app list and falls back without Explorer compatibility", async () => {
    const { workspaceCopyEntriesToSystemClipboard } = await import("../../lib/ipc");
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    expect(s.canPaste()).toBe(false);
    await s.setClipboardEntries([{ relativePath: "src/a.md", kind: "file" }, { relativePath: "src", kind: "dir" }]);
    expect(workspaceCopyEntriesToSystemClipboard).toHaveBeenCalledWith("/ws", ["src/a.md", "src"]);
    expect(s.canPaste()).toBe(true);
    expect(s.clipboard).toMatchObject({ workspace: "/ws", explorerCompatible: false, entries: [{ relativePath: "src/a.md" }, { relativePath: "src" }] });

    s.setWorkspace("/other");
    expect(s.clipboard).toBeNull();
    expect(s.canPaste()).toBe(false);
  });

  it("pasteEntry refuses a clipboard from another workspace", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    s.clipboard = { workspace: "/other", entries: [{ relativePath: "a.md", kind: "file" }], generation: 1, explorerCompatible: false };
    await expect(s.pasteEntry("")).rejects.toMatchObject({ code: "WB_ERR_WORKSPACE_INVALID" });
  });

  it("pasteEntry batches app clipboard sources and refreshes the destination", async () => {
    const { workspacePasteEntries } = await import("../../lib/ipc");
    vi.mocked(workspacePasteEntries).mockResolvedValueOnce({
      schema_version: 1,
      operation: "copy",
      results: [{ schema_version: 1, operation: "copy", relative_path: "src/a.md", kind: "file" }],
      failures: [{ relative_path: "gone.md", code: "WB_ERR_WORKSPACE_NOT_FOUND", detail: "missing" }],
    });
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    s.clipboard = { workspace: "/ws", entries: [{ relativePath: "a.md", kind: "file" }], generation: 1, explorerCompatible: false };
    const result = await s.pasteEntry("src");
    expect(workspacePasteEntries).toHaveBeenCalledWith("/ws", ["a.md"], "src");
    expect(result.results[0].relative_path).toBe("src/a.md");
    expect(result.failures[0].relative_path).toBe("gone.md");
  });

  it("deleteEntry removes cache and refreshes parent", async () => {
    const { workspaceDeleteEntry, workspaceList } = await import("../../lib/ipc");
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    vi.mocked(workspaceList).mockClear();
    await s.deleteEntry("a.md");
    expect(workspaceDeleteEntry).toHaveBeenCalledWith("/ws", "a.md");
    expect(workspaceList).toHaveBeenCalledWith("/ws", "", null);
  });

  it("renameEntry re-keys a renamed dir's expansion and unattributed children", async () => {
    const { workspaceRename } = await import("../../lib/ipc");
    vi.mocked(workspaceRename).mockResolvedValueOnce({
      schema_version: 1,
      operation: "rename",
      relative_path: "renamed",
      kind: "dir",
    });
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    s.tree["d"] = [
      { relative_path: "d/f.txt", name: "f.txt", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
    ];
    s.expanded.add("d");
    s.unattributed["d/f.txt"] = "created";
    s.unattributed["d"] = "modified";

    await s.renameEntry("d", "renamed");
    expect(s.expanded.has("renamed")).toBe(true);
    expect(s.expanded.has("d")).toBe(false);
    expect(s.tree["d"]).toBeUndefined(); // stale subtree cache dropped
    expect(s.unattributed["renamed/f.txt"]).toBe("created");
    expect(s.unattributed["renamed"]).toBe("modified");
    expect(s.unattributed["d/f.txt"]).toBeUndefined();
    expect(workspaceRename).toHaveBeenCalledWith("/ws", "d", "renamed");
  });
});

describe("workspaceExplorer refresh", () => {
  it("refreshRoot refreshes the artifact index before loading artifacts", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.refreshRoot();
    expect(artifactRefresh).toHaveBeenCalledWith("/ws");
  });

  it("root-level watcher changes never delete the loaded root tree", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    expect(s.rootNodes.length).toBeGreaterThan(0);

    s.handleWorkspaceChanges([
      { relative_path: "new.md", change_type: "created", kind: "file", revision: 1 },
    ]);

    expect(s.rootNodes.length).toBeGreaterThan(0);
    expect(s.unattributed["new.md"]).toBe("created");
  });

  it("directories (incl. empty folders) never surface as unattributed", async () => {
    // Root listing includes the new empty folder so the tree knows it is a dir.
    vi.mocked(workspaceList).mockImplementation(async (_ws: string, dir: string) => {
      if (dir === "") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "newdir", name: "newdir", kind: "dir", expandable: true, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      return { schema_version: 1, nodes: [], next_cursor: null, truncated: false };
    });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");

    // The watcher reports the new folder itself; with no children it is an
    // empty folder and must NOT appear in the Artifacts panel.
    s.handleWorkspaceChanges([
      { relative_path: "newdir", change_type: "created", kind: "dir", revision: 1 },
    ]);
    await new Promise((resolve) => setTimeout(resolve, 10)); // root reload
    await s.loadNewCreatedDirs(); // list its children (none)

    // Still tracked for recursion, but hidden from the display projection.
    expect(s.unattributed["newdir"]).toBe("created");
    expect(s.unattributedEntries.map((e) => e.relative_path)).toEqual([]);
  });
});

describe("workspaceExplorer user ignore (ui.explorer_ignore)", () => {
  it("drops ignored paths from the unattributed projection", async () => {
    const { loadSettings } = await import("../../lib/ipc");
    vi.mocked(loadSettings).mockResolvedValue({
      schemaVersion: 1,
      revision: 0,
      aiscCliPath: null,
      ui: { language: "auto", font_scale: 1.0, theme: "system", explorer_ignore: ["scratch", "logs"], default_tab_agent: "bash", default_new_page: "workspace" },
      terminal: { font_family: "", font_size: 14, line_height: 1.2, letter_spacing: 0, scrollback: 5000, renderer: "auto", smooth_scroll_duration: 100 },
      window: { remember_geometry: true, close_behavior: "quit", geometry: null },
      issues: [],
      corrupted: false,
      readOnly: false,
    });
    const settings = useSettingsStore();
    await settings.load();

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    s.handleWorkspaceChanges([
      { relative_path: "keep.md", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "scratch/out.bin", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "src/logs/x.log", change_type: "created", kind: "file", revision: 1 },
    ]);

    // Ignored paths are never ingested into the unattributed map at all.
    expect(s.unattributed["keep.md"]).toBe("created");
    expect(s.unattributed["scratch/out.bin"]).toBeUndefined();
    expect(s.unattributed["src/logs/x.log"]).toBeUndefined();
    expect(s.unattributedEntries.map((e) => e.relative_path)).toEqual(["keep.md"]);
  });
});

describe("workspaceExplorer transient temp files", () => {
  it("drops atomic-write temp files from the unattributed projection", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    s.handleWorkspaceChanges([
      { relative_path: "reports/result.md", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "reports/result.md.tmp.1234", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "reports/result.md.tmp", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "src/notes.md~", change_type: "created", kind: "file", revision: 1 },
      { relative_path: "src/.#main.ts", change_type: "created", kind: "file", revision: 1 },
    ]);

    expect(s.unattributed["reports/result.md"]).toBe("created");
    expect(s.unattributed["reports/result.md.tmp.1234"]).toBeUndefined();
    expect(s.unattributed["reports/result.md.tmp"]).toBeUndefined();
    expect(s.unattributed["src/notes.md~"]).toBeUndefined();
    expect(s.unattributed["src/.#main.ts"]).toBeUndefined();
    expect(s.unattributedEntries.map((e) => e.relative_path)).toEqual(["reports/result.md"]);
  });
});

describe("workspaceExplorer new directory handling", () => {
  it("lists children of a newly-created directory and marks them unattributed", async () => {
    vi.mocked(workspaceList).mockImplementation(async (_ws: string, dir: string) => {
      if (dir === "") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "newdir", name: "newdir", kind: "dir", expandable: true, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      if (dir === "newdir") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "newdir/file.txt", name: "file.txt", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      return { schema_version: 1, nodes: [], next_cursor: null, truncated: false };
    });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");

    s.handleWorkspaceChanges([
      { relative_path: "newdir", change_type: "created", kind: "dir", revision: 1 },
    ]);

    // handleWorkspaceChanges schedules root reload -> new-dir listing.
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(s.tree["newdir"]?.map((n) => n.relative_path)).toEqual(["newdir/file.txt"]);
    expect(s.unattributed["newdir/file.txt"]).toBe("created");
  });
});

describe("workspaceExplorer nested tree + pagination", () => {
  it("visibleNodes recursively flattens expanded directories", async () => {
    vi.mocked(workspaceList).mockImplementation(async (_ws: string, dir: string) => {
      if (dir === "") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "src", name: "src", kind: "dir", expandable: true, artifact_badges: [], change_state: "unknown" },
            { relative_path: "a.md", name: "a.md", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      if (dir === "src") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "src/main.ts", name: "main.ts", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
            { relative_path: "src/lib", name: "lib", kind: "dir", expandable: true, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      if (dir === "src/lib") {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "src/lib/file.ts", name: "file.ts", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: null,
          truncated: false,
        };
      }
      return { schema_version: 1, nodes: [], next_cursor: null, truncated: false };
    });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    await s.toggleDir("src");
    await s.loadDir("src");
    await s.toggleDir("src/lib");
    await s.loadDir("src/lib");

    // Depth-first preorder matches the rendered tree: an expanded dir's
    // children appear immediately below it (APG tree keyboard order). Inside
    // `src` the R2 grouping puts the `lib` dir before `main.ts`.
    expect(s.visibleNodes.map((n) => n.relative_path)).toEqual([
      "src",
      "src/lib",
      "src/lib/file.ts",
      "src/main.ts",
      "a.md",
    ]);
  });

  it("loadDir keeps pagination cursor and loadMore appends the next page", async () => {
    let calls = 0;
    vi.mocked(workspaceList).mockImplementation(async () => {
      calls += 1;
      if (calls === 1) {
        return {
          schema_version: 1,
          nodes: [
            { relative_path: "a.md", name: "a.md", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
          ],
          next_cursor: "1",
          truncated: true,
        };
      }
      return {
        schema_version: 1,
        nodes: [
          { relative_path: "b.md", name: "b.md", kind: "file", expandable: false, artifact_badges: [], change_state: "unknown" },
        ],
        next_cursor: null,
        truncated: false,
      };
    });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    expect(s.tree[""]).toHaveLength(1);
    expect(s.nextCursors[""]).toBe("1");
    expect(s.truncatedDirs[""]).toBe(true);

    await s.loadMore("");
    expect(s.tree[""]).toHaveLength(2);
    expect(s.nextCursors[""]).toBeNull();
    expect(s.truncatedDirs[""]).toBe(false);
  });
});

describe("workspaceExplorer record path verification", () => {
  it("treats a path as missing when its directory cannot be listed", async () => {
    const { workspaceList } = await import("../../lib/ipc");
    vi.mocked(workspaceList).mockRejectedValueOnce({ code: "WB_ERR_WORKSPACE_INVALID", message: "not a directory" });
    const s = useWorkspaceExplorerStore();
    const missing = await s.missingRecordPaths("/ws", ["moved/gone.md"]);
    expect(missing.has("moved/gone.md")).toBe(true);
  });
});


describe("workspaceExplorer b19 data-root conversation push", () => {
  async function startWatching(workspace = "/ws") {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace(workspace);
    // setWorkspace fires startWatching without awaiting it.
    await new Promise((r) => setTimeout(r, 0));
    await s.startWatching(workspace);
    return s;
  }

  it("notifies Work Records when the Rust data-root watcher reports a transcript", async () => {
    await startWatching("/ws");
    const listener = eventListeners.get("conversation://activity");
    expect(listener).toBeTruthy();

    listener!({ payload: { workspace: "/ws" } });
    await new Promise((r) => setTimeout(r, 0));
    expect(notifySpy).toHaveBeenCalledTimes(1);
    expect(notifySpy).toHaveBeenCalledWith("/ws");
  });

  it("drops activity reported for a different workspace", async () => {
    await startWatching("/ws");
    eventListeners.get("conversation://activity")!({ payload: { workspace: "/other" } });
    await new Promise((r) => setTimeout(r, 0));
    expect(notifySpy).not.toHaveBeenCalled();
  });

  it("no longer treats workspace-relative claude/projects paths as transcripts", async () => {
    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    s.handleWorkspaceChanges([
      { relative_path: "claude/projects/abc.jsonl", change_type: "created", kind: "file", revision: 1 },
    ]);
    await new Promise((r) => setTimeout(r, 0));
    expect(notifySpy).not.toHaveBeenCalled();
  });
});

describe("workspaceExplorer R2 listing order", () => {
  // Remote SSH listings arrive in the serve `fs.list` order (flat, mixed
  // dirs/files); local listings come pre-sorted from Rust. The store must
  // normalize both to the same sidebar order: dirs first, then files, each
  // group alphabetical (case-insensitive, byte tiebreak — mirrors the Rust
  // `list_workspace` comparator so local and remote agree).
  function node(relative_path: string, kind: "file" | "dir") {
    return {
      relative_path,
      name: relative_path.split("/").pop()!,
      kind,
      expandable: kind === "dir",
      artifact_badges: [],
      change_state: "unknown",
    };
  }

  it("groups directories before files and sorts inside each group", async () => {
    vi.mocked(workspaceList).mockResolvedValueOnce({
      schema_version: 1,
      // Flat alphabetical order, as a remote listing would return it.
      nodes: [node("a.md", "file"), node("B.md", "file"), node("docs", "dir"), node("src", "dir"), node("z.txt", "file")],
      next_cursor: null,
      truncated: false,
    });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");

    expect(s.rootNodes.map((n) => n.name)).toEqual(["docs", "src", "a.md", "B.md", "z.txt"]);
  });

  it("keeps the ordering when a later page is appended", async () => {
    vi.mocked(workspaceList)
      .mockResolvedValueOnce({
        schema_version: 1,
        nodes: [node("b.md", "file"), node("beta", "dir")],
        next_cursor: "1",
        truncated: true,
      })
      .mockResolvedValueOnce({
        schema_version: 1,
        nodes: [node("a.md", "file"), node("alpha", "dir")],
        next_cursor: null,
        truncated: false,
      });

    const s = useWorkspaceExplorerStore();
    s.setWorkspace("/ws");
    await s.loadDir("");
    await s.loadMore("");

    expect(s.rootNodes.map((n) => n.name)).toEqual(["alpha", "beta", "a.md", "b.md"]);
  });
});
