/**
 * Stage 3 (3c, WX-01/02): Workspace Explorer + Agent Artifact store.
 *
 * Lazy tree: directories are listed on demand (never a full recursion), keyed
 * by their relative path in `tree`; `expanded` tracks open directories.
 * Artifacts come from the merged Workbench index (a projection of the CLI's
 * manifest registries; the watcher's unattributed changes are separate).
 */
import { defineStore } from "pinia";
import { listen } from "@tauri-apps/api/event";
import {
  artifactList,
  artifactRefresh,
  conversationDelete,
  conversationList,
  conversationCancel,
  conversationPreflight,
  conversationRead,
  conversationExportMarkdown,
  conversationRename,
  recordWebImage,
  workspaceCopyEntriesToSystemClipboard,
  workspaceCopyPath,
  workspaceDeleteEntry,
  workspacePasteEntries,
  workspacePasteSystemClipboard,
  workspaceGitDiff,
  workspaceGitInfo,
  workspaceGitStatus,
  workspaceCreateDir,
  workspaceCreateFile,
  workspaceList,
  workspaceOpen,
  workspaceReadImage,
  workspaceRename,
  workspaceMove,
  workspaceReveal,
  workspaceWatchStart,
  workspaceWatchStop,
} from "../lib/ipc";
import { useSettingsStore } from "./settings";
import type { WorkspaceListResult } from "../types";
import { i18n } from "../i18n";
import { openUrl } from "@tauri-apps/plugin-opener";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { recordLink } from "../features/history/conversationReading";
import type {
  ArtifactRecord,
  ConversationSummary,
  WorkspaceMutationResult,
  WorkspaceBatchResult,
  WorkspaceNode,
} from "../types";

interface WorkspaceChangeBatch {
  /** The WATCHED workspace path (IDEA-3 3e): lets the frontend drop batches
   * from a just-replaced watcher during rapid workspace switches. Absent in
   * payloads from older backends (treated as unscoped = accepted). */
  workspace?: string;
  changes: Array<{
    relative_path: string;
    change_type: string;
    kind: string;
    revision: number;
  }>;
  overflow: boolean;
  stale: boolean;
}

/** One workspace's cached Explorer state (IDEA-3 3e: per-path cache —
 * switching back restores the tree instead of re-listing from scratch). */
interface ExplorerCache {
  tree: Record<string, WorkspaceNode[]>;
  expanded: Set<string>;
  loading: Record<string, boolean>;
  loadingMore: Record<string, boolean>;
  errors: Record<string, string>;
  nextCursors: Record<string, string | null>;
  truncatedDirs: Record<string, boolean>;
  unattributed: Record<string, string>;
  stale: boolean;
}

export type ExplorerKind = "explorer" | "work-records" | "conversations" | "artifacts" | "services" | "providers" | "extensions";

/** Stage 11 (D11-02/D11-03): the in-app file clipboard. Short-lived store
 *  state — copy never touches the OS text clipboard. Single source entry
 *  only; invalidated on workspace switch or when the source disappears. */
export interface ExplorerClipboardEntry {
  relativePath: string;
  kind: "file" | "dir";
}

export interface ExplorerClipboard {
  workspace: string;
  entries: ExplorerClipboardEntry[];
  generation: number;
  /** True only after the native Windows CF_HDROP write succeeded. */
  explorerCompatible: boolean;
}

/** Extract the stable WB_ERR_* code from an invoke rejection. The Rust side
 *  rejects with the serialized WorkbenchError struct; UI routing must key on
 *  the code, never on message text (06 §2). */
export function errorCodeOf(e: unknown): string {
  if (e && typeof e === "object" && "code" in e) {
    const code = (e as { code?: unknown }).code;
    if (typeof code === "string") return code;
  }
  return "";
}

/** Backend workspace error code -> UI message key, plus whether the
 *  workspace/directory itself is gone/invalid (permanent) rather than a
 *  transient failure. Single source of truth for the explorer store,
 *  ConversationsPane and WorkspaceExplorer (b5 review #4/#7). */
export const WORKSPACE_ERRORS: Record<string, { i18n: string; gone?: boolean }> = {
  WB_ERR_WORKSPACE_CONFLICT: { i18n: "explorer.error.conflict" },
  WB_ERR_WORKSPACE_INVALID: { i18n: "explorer.error.invalid", gone: true },
  WB_ERR_WORKSPACE_NOT_FOUND: { i18n: "explorer.error.notFound", gone: true },
  WB_ERR_WORKSPACE_READ_ONLY: { i18n: "explorer.error.readOnly" },
  WB_ERR_WORKSPACE_IO: { i18n: "explorer.error.io" },
};

export const WORKSPACE_ERROR_DEFAULT_I18N = "explorer.error.default";

/** Map an invoke rejection to its localized explorer error message key. */
export function workspaceErrorI18n(error: unknown): string {
  const code = errorCodeOf(error) as keyof typeof WORKSPACE_ERRORS;
  return WORKSPACE_ERRORS[code]?.i18n ?? WORKSPACE_ERROR_DEFAULT_I18N;
}

/** True when the backend reports the workspace/directory itself as gone or
 *  invalid, so callers stop retrying and treat affected paths as missing. */
export function isWorkspaceGoneError(error: unknown): boolean {
  const code = errorCodeOf(error) as keyof typeof WORKSPACE_ERRORS;
  return WORKSPACE_ERRORS[code]?.gone === true;
}

/** Parent directory of a workspace-relative path ("" = root). */
function parentDirOf(relativePath: string): string {
  const idx = relativePath.lastIndexOf("/");
  return idx >= 0 ? relativePath.slice(0, idx) : "";
}

/** User-configured Explorer ignore names (`ui.explorer_ignore`). Matched
 *  against any path component (mirrors the Rust listing/watcher ignore). */
function explorerIgnoreSet(): Set<string> {
  const settings = useSettingsStore();
  return new Set(settings.doc?.ui.explorer_ignore ?? []);
}

/** Atomic-write / editor temp files (`report.md.tmp.1234`, `foo.tmp`,
 *  `foo.temp`, `file~`, `.swp`, `.#file`, `~$lock`). These are transient
 *  writes the agent renames over the real file; they must not surface as
 *  unattributed changes even if the watcher already emitted them. Mirrors the
 *  Rust watcher/listing `is_temp_file`. */
function isTempFile(relative: string): boolean {
  const name = relative.split("/").pop() ?? relative;
  if (!name) return false;
  const lower = name.toLowerCase();
  if (lower.includes(".tmp.") || lower.endsWith(".tmp") || lower.endsWith(".temp")) {
    return true;
  }
  return (
    name.endsWith("~") ||
    name.endsWith(".swp") ||
    name.endsWith(".swo") ||
    name.startsWith(".#") ||
    name.startsWith("~$")
  );
}

/** True when a workspace-relative path sits under an ignored name (or is
 *  itself a transient temp file). */
function isIgnoredPath(relative: string): boolean {
  if (isTempFile(relative)) return true;
  const ignore = explorerIgnoreSet();
  if (ignore.size === 0) return false;
  return relative.split("/").some((part) => ignore.has(part));
}

/** R2 (#4): Explorer listing order shared by local and remote workspaces —
 *  directories first, then files; inside each group alphabetical. Name
 *  comparison is case-insensitive then raw-string, mirroring the Rust
 *  `list_workspace` comparator so a flat remote `fs.list` order renders the
 *  same as the locally pre-sorted listing. */
function compareWorkspaceNodes(a: WorkspaceNode, b: WorkspaceNode): number {
  const aDir = a.kind === "dir";
  const bDir = b.kind === "dir";
  if (aDir !== bDir) return aDir ? -1 : 1;
  const al = a.name.toLowerCase();
  const bl = b.name.toLowerCase();
  if (al < bl) return -1;
  if (al > bl) return 1;
  if (a.name < b.name) return -1;
  if (a.name > b.name) return 1;
  return 0;
}

/** 2.1.9 T4 (#28): semantic equality for one directory listing — every
 *  field the tree rows render or the projection consumes. */
function nodesEquivalent(a: WorkspaceNode[], b: WorkspaceNode[]): boolean {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    const x = a[i];
    const y = b[i];
    if (
      x.relative_path !== y.relative_path ||
      x.name !== y.name ||
      x.kind !== y.kind ||
      x.expandable !== y.expandable ||
      x.change_state !== y.change_state ||
      x.artifact_badges.length !== y.artifact_badges.length ||
      x.artifact_badges.some((bd, j) => bd !== y.artifact_badges[j])
    ) {
      return false;
    }
  }
  return true;
}

/** Non-reactive module-level cleanup handles for Tauri event subscriptions. */
let watcherUnlisteners: Array<() => void> = [];

export const useWorkspaceExplorerStore = defineStore("workspaceExplorer", {
  state: () => ({
    workspace: null as string | null,
    /** IDEA-3 (3e): per-workspace Explorer caches (switch-back is instant). */
    caches: {} as Record<string, ExplorerCache>,
    /** Directory children keyed by relative dir ("" = root). */
    tree: {} as Record<string, WorkspaceNode[]>,
    /** Directories the user has expanded. */
    expanded: new Set<string>(),
    /** Per-directory loading flag. */
    loading: {} as Record<string, boolean>,
    /** Per-directory "load more" flag. */
    loadingMore: {} as Record<string, boolean>,
    /** Per-directory error message. */
    errors: {} as Record<string, string>,
    /** Per-directory pagination cursor. */
    nextCursors: {} as Record<string, string | null>,
    /** Per-directory truncated flag (more pages available). */
    truncatedDirs: {} as Record<string, boolean>,
    /** The merged artifact index (manifest facts). */
    artifacts: [] as ArtifactRecord[],
    artifactsLoading: false,
    artifactsLoadingMore: false,
    artifactsError: null as string | null,
    /** Artifact list pagination. */
    artifactsNextCursor: null as number | null,
    /** Watcher overflow: Explorer may be stale until a bounded rescan. */
    stale: false,
    /** v2.1.8 T4: agent history conversations (变更页第 5 组). */
    conversations: [] as ConversationSummary[],
    conversationsLoading: false,
    conversationInputDegraded: false,
    conversationPagingDegraded: false,
    listGeneration: 0,
    conversationsError: null as string | null,
    /** Per-conversation inline resume error (preflight failure keeps the
     *  layout — no tab is created; design §1c). */
    resumeErrors: {} as Record<string, string>,
    resumePending: {} as Record<string, boolean>,
    /** 批 2 聊天式 UI: the conversation the read-only viewer overlay is
     *  open on (null = closed). The viewer component owns its own paging
     *  state; this only anchors the overlay + its title. */
    conversationViewer: null as {
      agent: "claude" | "codex";
      conversationId: string;
      title: string;
    } | null,
    /** Unattributed changes (watcher projection, never agent provenance). */
    unattributed: {} as Record<string, string>,
    activeKind: "explorer" as ExplorerKind,
    /** Stage 11: in-app file clipboard (copy action). Cleared when the
     *  workspace changes so a stale source can never be pasted elsewhere. */
    clipboard: null as ExplorerClipboard | null,
    clipboardGeneration: 0,
    // --- v2.1.13 changes-page: git dual source (D-6). "git" only when the
    // local workspace is a repo AND host git answered; otherwise "watcher".
    changesSource: "watcher" as "watcher" | "git",
    gitBranch: "",
    gitEntries: [] as Array<{ path: string; x: string; y: string; renameFrom?: string }>,
    gitDiff: null as { path: string; unified: string; binary: boolean; truncated: boolean } | null,
    gitDiffLoading: false,
    lastGitProbe: 0,
  }),

  getters: {
    historyReadOnly: state => state.conversationInputDegraded || state.conversationPagingDegraded,
    rootNodes: (s) => s.tree[""] ?? [],
    artifactDeliverables: (s) => s.artifacts.filter((a) => a.kind === "deliverable"),
    artifactSourceChanges: (s) => s.artifacts.filter((a) => a.kind === "source_change"),
    artifactGenerated: (s) => s.artifacts.filter((a) => a.kind === "generated_output"),
    nodeChildren: (s) => (dir: string) => s.tree[dir] ?? [],
    isExpanded: (s) => (dir: string) => s.expanded.has(dir),
    isLoading: (s) => (dir: string) => !!s.loading[dir],
    isLoadingMore: (s) => (dir: string) => !!s.loadingMore[dir],
    isTruncated: (s) => (dir: string) => !!s.truncatedDirs[dir] && !!s.nextCursors[dir],
    unattributedEntries: (
      s,
    ): Array<{ relative_path: string; change_type: string }> => {
      // Directories are structural containers, not artifacts: a newly-created
      // (possibly empty) folder must not appear in the Artifacts panel even
      // though the watcher reports it as an unattributed change. Only files
      // (and their descendants) surface. We still keep dirs in `unattributed`
      // so `loadNewCreatedDirs` can list their children.
      const dirPaths = new Set<string>();
      for (const list of Object.values(s.tree)) {
        for (const n of list) {
          if (n.kind === "dir") dirPaths.add(n.relative_path);
        }
      }
      const visible = (p: string) => !isIgnoredPath(p) && !dirPaths.has(p);
      return Object.entries(s.unattributed)
        .filter(([p]) => visible(p))
        .map(([relative_path, change_type]) => ({ relative_path, change_type }))
        .sort((a, b) => a.relative_path.localeCompare(b.relative_path));
    },
    /** Flatten the currently expanded tree for APG keyboard navigation.
     *  Only expanded directories are descended into; unexpanded subtrees stay lazy. */
    visibleNodes: (s) => {
      const out: WorkspaceNode[] = [];
      const visit = (nodes: WorkspaceNode[]) => {
        for (const n of nodes) {
          out.push(n);
          if (n.kind === "dir" && s.expanded.has(n.relative_path)) {
            visit(s.tree[n.relative_path] ?? []);
          }
        }
      };
      visit(s.tree[""] ?? []);
      return out;
    },
    /** Directories that have more pages to load and are currently expanded. */
    truncatedExpandedDirs: (s) => {
      const dirs: string[] = [];
      if (s.truncatedDirs[""] && s.nextCursors[""]) {
        dirs.push("");
      }
      const visit = (nodes: WorkspaceNode[]) => {
        for (const n of nodes) {
          if (n.kind === "dir" && s.expanded.has(n.relative_path)) {
            if (s.truncatedDirs[n.relative_path] && s.nextCursors[n.relative_path]) {
              dirs.push(n.relative_path);
            }
            visit(s.tree[n.relative_path] ?? []);
          }
        }
      };
      visit(s.tree[""] ?? []);
      return dirs;
    },
  },

  actions: {
    setWorkspace(workspace: string) {
      if (this.workspace !== workspace) {
        void this.stopWatching();
        // IDEA-3 (3e): snapshot the outgoing workspace; restore a prior cache
        // for the incoming one instead of destroying everything. Rapid A→B→A
        // switches keep A's tree, expansions and unattributed projection.
        if (this.workspace) {
          this.caches[this.workspace] = {
            tree: this.tree,
            expanded: this.expanded,
            loading: {},
            loadingMore: {},
            errors: this.errors,
            nextCursors: this.nextCursors,
            truncatedDirs: this.truncatedDirs,
            unattributed: this.unattributed,
            stale: this.stale,
          };
        }
        const cached = this.caches[workspace];
        if (cached) {
          this.tree = cached.tree;
          this.expanded = cached.expanded;
          this.loading = {};
          this.loadingMore = {};
          this.errors = cached.errors;
          this.nextCursors = cached.nextCursors;
          this.truncatedDirs = cached.truncatedDirs;
          this.unattributed = cached.unattributed;
          this.stale = cached.stale;
        } else {
          this.tree = {};
          this.expanded = new Set();
          this.loading = {};
          this.loadingMore = {};
          this.errors = {};
          this.nextCursors = {};
          this.truncatedDirs = {};
          this.unattributed = {};
          this.stale = false;
        }
        this.workspace = workspace;
        this.artifacts = [];
        this.artifactsNextCursor = null;
        this.changesSource = "watcher";
        this.gitBranch = "";
        this.gitEntries = [];
        this.gitDiff = null;
        // v2.1.8 T4: conversations belong to the outgoing workspace; inline
        // resume errors equally so.
        this.conversations = [];
        this.conversationInputDegraded = false;
        this.conversationPagingDegraded = false;
        this.conversationsLoading = false;
        this.listGeneration++;
        this.resumeErrors = {};
        // 批 2: the read-only viewer reads THIS workspace's transcript.
        this.conversationViewer = null;
        // A copied entry belongs to its workspace; pasting into another
        // workspace must be refused (02 §3), so drop the buffer on switch.
        this.clipboard = null;
        void this.startWatching(workspace);
      }
    },

    /** Start the backend watcher and subscribe to change/stale events. */
    async startWatching(workspace: string) {
      await this.stopWatching();
      try {
        await workspaceWatchStart(workspace);
      } catch {
        // watcher is best-effort; Explorer still works via manual refresh
      }
      const unlisteners: Array<() => void> = [];
      const unlistenChanged = await listen<WorkspaceChangeBatch>("workspace://changed", (ev) => {
        // IDEA-3 (3e): scope by the watched path — a batch from a just-
        // replaced watcher (rapid workspace switch) must not mutate the new
        // workspace's tree. Unscoped payloads (older backends) pass through.
        if (ev.payload.workspace && ev.payload.workspace !== workspace) return;
        this.handleWorkspaceChanges(ev.payload.changes);
      });
      unlisteners.push(unlistenChanged);
      const unlistenStale = await listen<WorkspaceChangeBatch>("workspace://stale", (ev) => {
        if (ev.payload.workspace && ev.payload.workspace !== workspace) return;
        this.stale = true;
        // Bounded rescan: re-list the root; clear stale once loaded.
        void this.loadDir("", true).then(() => {
          this.stale = false;
        });
      });
      unlisteners.push(unlistenStale);
      const unlistenConversation = await listen<{ workspace?: string }>(
        "conversation://activity",
        (ev) => {
          // b19 fix: provider transcripts live under the DATA ROOT, watched by
          // a dedicated Rust watcher (the workspace watcher cannot see them).
          // Scope by the watched path so a just-replaced watcher can't push
          // another workspace's Work Records. The backend already debounces.
          if (ev.payload.workspace && ev.payload.workspace !== workspace) return;
          void import("./workRecords").then(({ useWorkRecordsStore }) => {
            useWorkRecordsStore().notifySessionActivity(workspace);
          });
        },
      );
      unlisteners.push(unlistenConversation);
      watcherUnlisteners = unlisteners;
    },

    async stopWatching() {
      for (const unlisten of watcherUnlisteners.splice(0)) {
        try {
          unlisten();
        } catch {
          // noop
        }
      }
      try {
        await workspaceWatchStop();
      } catch {
        // noop
      }
    },

    /** Update unattributed state and refresh/drop affected directory caches. */
    handleWorkspaceChanges(changes: WorkspaceChangeBatch["changes"]) {
      // Git source: watcher events are just freshness triggers - the list
      // itself comes from `git status` (throttled), nothing accumulates.
      if (this.changesSource === "git") {
        void this.refreshChangesSource();
      }
      const parents = new Set<string>();
      for (const c of changes) {
        if (isIgnoredPath(c.relative_path)) {
          // User-configured ignores hide dependency/build/state noise from the
          // Artifacts panel even when the watcher already emitted it.
          continue;
        }
        if (this.changesSource !== "git") {
          this.unattributed[c.relative_path] = c.change_type;
        }
        const idx = c.relative_path.lastIndexOf("/");
        const parent = idx >= 0 ? c.relative_path.slice(0, idx) : "";
        parents.add(parent);
      }
      this.applyChangeStates();
      // Immediately re-list loaded parent dirs so new files appear without
      // a manual refresh; unexpanded dirs just drop their cache. The root
      // ("") is always loaded and must never be deleted by a change event.
      const reloadTasks: Promise<void>[] = [];
      for (const parent of parents) {
        if (this.tree[parent] && (parent === "" || this.expanded.has(parent))) {
          reloadTasks.push(this.loadDir(parent, true));
        } else if (parent !== "") {
          delete this.tree[parent];
          delete this.nextCursors[parent];
          delete this.truncatedDirs[parent];
        }
      }
      // A newly-created folder may not be watched recursively on all
      // platforms. List it once immediately after its parent reloaded so
      // files created inside it also become visible without manual refresh.
      void Promise.all(reloadTasks).then(() => this.loadNewCreatedDirs());
    },

    /** v2.1.13 changes-page: probe the git source (throttled to one per 2s
     *  since watcher events and activation both land here). Falls back to
     *  the watcher source for remote/non-repo/no-git workspaces - silently,
     *  per D-6 (non-repo is a normal state, never an error). */
    async refreshChangesSource(force = false) {
      const now = Date.now();
      if (!force && now - this.lastGitProbe < 2000) return;
      this.lastGitProbe = now;
      if (!this.workspace || this.workspace.startsWith("/")) {
        this.changesSource = "watcher";
        return;
      }
      try {
        const info = await workspaceGitInfo(this.workspace);
        if (!info.available) {
          this.changesSource = "watcher";
          this.gitEntries = [];
          this.gitBranch = "";
          this.closeGitDiff();
          return;
        }
        this.changesSource = "git";
        this.gitBranch = info.branch;
        this.gitEntries = await workspaceGitStatus(this.workspace);
      } catch {
        this.changesSource = "watcher";
      }
    },

    /** Read-only unified diff for one changed file (git source only). */
    async openGitDiff(path: string) {
      if (this.changesSource !== "git" || !this.workspace) return;
      this.gitDiffLoading = true;
      try {
        const d = await workspaceGitDiff(this.workspace, path);
        this.gitDiff = { path, unified: d.unified, binary: d.binary, truncated: d.truncated };
      } catch {
        this.gitDiff = null;
      } finally {
        this.gitDiffLoading = false;
      }
    },

    closeGitDiff() {
      this.gitDiff = null;
    },
    /** Re-apply watcher-derived change_state to loaded tree nodes. With a
     *  dir only that directory is rescanned (S5/R3 — the poll loop used to
     *  walk EVERY loaded directory's nodes on every 1.5s tick); no arg
     *  rescans everything (workspace switch / reset). */
    applyChangeStates(dir?: string) {
      const lists = dir === undefined ? Object.values(this.tree) : [this.tree[dir]];
      for (const list of lists) {
        if (!list) continue;
        for (const node of list) {
          const change = this.unattributed[node.relative_path];
          if (change) {
            node.change_state = change;
          }
        }
      }
    },

    /** Lazily load a directory's children. No-op if already loaded or loading.
     *  `silent` (S5/R2): the 1.5s background poll must NOT flip the loading
     *  flag — a big dir listing slower than the interval kept the spinner
     *  permanently on ("疯狂转圈"). User-initiated loads keep the spinner. */
    async loadDir(dir: string, force = false, markCreated = false, silent = false) {
      if (!this.workspace) return;
      if (this.loading[dir]) return;
      if (!force && this.tree[dir]) return;
      const previous = this.tree[dir] ?? [];
      const previousPaths = new Set(previous.map((n) => n.relative_path));
      if (!silent) this.loading[dir] = true;
      this.errors[dir] = "";
      try {
        const result = await workspaceList(this.workspace, dir, null);
        result.nodes.sort(compareWorkspaceNodes);
        // 2.1.9 T4 (#28): identity gate — a semantically identical listing
        // keeps the previous array REFERENCE. The 1.5s poll used to swap in
        // a fresh array of fresh node objects on every silent tick, which
        // re-ran visibleNodes and re-patched every row 40×/min even on an
        // idle workspace (whole-tree repaint flicker on software-rendered
        // VMs; the runtime store's snapshot gate solved the same pattern
        // for its 5s poll in v2.1.7 s5b).
        if (!nodesEquivalent(previous, result.nodes)) {
          this.tree[dir] = result.nodes;
        }
        this.nextCursors[dir] = result.next_cursor;
        this.truncatedDirs[dir] = result.truncated;
        // When this is a forced refresh of an already-loaded directory, mark
        // paths that appeared/disappeared since the last listing so the
        // Artifacts panel can surface them even if the live watcher missed the
        // event (e.g. the Explorer was hidden or the app just started).
        if (force && previous.length > 0 && this.changesSource !== "git") {
          const currentPaths = new Set(result.nodes.map((n) => n.relative_path));
          for (const path of currentPaths) {
            if (!previousPaths.has(path) && !this.unattributed[path] && !isIgnoredPath(path)) {
              this.unattributed[path] = "created";
            }
          }
          for (const path of previousPaths) {
            if (!currentPaths.has(path) && !this.unattributed[path] && !isIgnoredPath(path)) {
              this.unattributed[path] = "deleted";
            }
          }
        } else if (markCreated && previous.length === 0 && this.changesSource !== "git") {
          // This directory itself is newly created: its immediate children are
          // new to the user too, so surface them as unattributed immediately.
          for (const node of result.nodes) {
            if (!this.unattributed[node.relative_path] && !isIgnoredPath(node.relative_path)) {
              this.unattributed[node.relative_path] = "created";
            }
          }
        }
        this.applyChangeStates(dir);
      } catch (e) {
        this.errors[dir] = String(e);
      } finally {
        if (!silent) this.loading[dir] = false;
      }
    },

    async sessionDirectories(workspace: string, parent: string): Promise<string[]> {
      const folders: string[] = [];
      let cursor: string | null = null;
      do {
        const page: import("../types").WorkspaceListResult = await workspaceList(workspace, parent, cursor);
        folders.push(...page.nodes.filter(node => node.kind === "dir").map(node => node.relative_path));
        cursor = page.next_cursor;
      } while (cursor);
      return folders.sort();
    },

    /** Load the next page for an already-listed directory. */
    async loadMore(dir: string) {
      if (!this.workspace) return;
      if (this.loadingMore[dir]) return;
      const cursor = this.nextCursors[dir];
      if (!cursor) return;
      this.loadingMore[dir] = true;
      try {
        const result = await workspaceList(this.workspace, dir, cursor);
        const existing = this.tree[dir] ?? [];
        const seen = new Set(existing.map((n) => n.relative_path));
        const fresh = result.nodes.filter((n) => !seen.has(n.relative_path));
        this.tree[dir] = [...existing, ...fresh].sort(compareWorkspaceNodes);
        this.nextCursors[dir] = result.next_cursor;
        this.truncatedDirs[dir] = result.truncated;
        this.applyChangeStates();
      } catch (e) {
        this.errors[dir] = String(e);
      } finally {
        this.loadingMore[dir] = false;
      }
    },

    async toggleDir(dir: string) {
      if (this.expanded.has(dir)) {
        this.expanded.delete(dir);
        return;
      }
      this.expanded.add(dir);
      if (!this.tree[dir]) {
        await this.loadDir(dir);
      }
    },

    async refreshArtifacts() {
      if (this.workspace) {
        try {
          await artifactRefresh(this.workspace);
        } catch {
          // refresh is best-effort; the existing index may still be usable
        }
      }
      await this.loadArtifacts(true);
    },

    async refreshRoot() {
      // Run artifact refresh and the root listing concurrently so the tree is
      // not blocked behind index import (large registries can be slow).
      await Promise.all([
        this.refreshArtifacts(),
        this.loadDir("", true),
      ]);
    },

    /** Poll loaded/expanded directories as a realtime fallback when the
     *  native watcher is not delivering events reliably. The directory
     *  diff logic keeps this cheap: only changed dirs produce UI work. */
    async pollLoadedDirs() {
      if (!this.workspace || this.stale) return;
      const dirs = new Set<string>([""]);
      for (const dir of this.expanded) {
        dirs.add(dir);
      }
      const tasks: Promise<void>[] = [];
      for (const dir of dirs) {
        if (this.tree[dir] && !this.loading[dir]) {
          tasks.push(this.loadDir(dir, true, false, true /* silent poll (S5/R2) */));
        }
      }
      await Promise.all(tasks);
      await this.loadNewCreatedDirs();
    },

    /** Recursively list newly-created directories (bounded depth) so files
     *  created inside a just-created folder appear without manual refresh. */
    async loadNewCreatedDirs() {
      if (!this.workspace) return;
      for (let round = 0; round < 8; round += 1) {
        const pending: string[] = [];
        for (const list of Object.values(this.tree)) {
          for (const node of list) {
            if (
              node.kind === "dir" &&
              this.unattributed[node.relative_path] === "created" &&
              !this.tree[node.relative_path] &&
              !this.loading[node.relative_path]
            ) {
              pending.push(node.relative_path);
            }
          }
        }
        if (pending.length === 0) break;
        await Promise.all(
          pending.map((dir) => this.loadDir(dir, false, true, true /* silent */)),
        );
      }
    },

    async loadArtifacts(force = false) {
      if (!this.workspace) return;
      if (this.artifactsLoading) return;
      if (!force && this.artifacts.length > 0 && this.artifactsNextCursor === null) return;
      this.artifactsLoading = true;
      this.artifactsError = null;
      try {
        const result = await artifactList();
        this.artifacts = result.artifacts;
        this.artifactsNextCursor = result.next_cursor;
      } catch (e) {
        this.artifactsError = String(e);
      } finally {
        this.artifactsLoading = false;
      }
    },

    async loadMoreArtifacts() {      if (!this.workspace) return;
      if (this.artifactsLoadingMore) return;
      if (this.artifactsNextCursor === null) return;
      this.artifactsLoadingMore = true;
      try {
        const result = await artifactList(null, this.artifactsNextCursor);
        const seen = new Set(this.artifacts.map((a) => a.artifact_id));
        const fresh = result.artifacts.filter((a) => !seen.has(a.artifact_id));
        this.artifacts = [...this.artifacts, ...fresh];
        this.artifactsNextCursor = result.next_cursor;
      } catch (e) {
        this.artifactsError = String(e);
      } finally {
        this.artifactsLoadingMore = false;
      }
    },

    // --- v2.1.8 T4: agent history conversations (变更页第 5 组) ---

    /** Load the workspace's agent history conversations (most recent first;
     *  the CLI owns ordering). Called when the 变更 tab activates. */
    /** P2-4: the ONE activation path for side views — rail icons AND the
     * command palette land here (activation side effects: conversations
     * ALWAYS rescan on activation (v2.1.8 T4), services take a fresh list).
     * The facade import is DYNAMIC: a static one would cycle
     * runtime.ts → workspaceRuntime → … back into this module. */
    activateView(kind: ExplorerKind) {
      this.activeKind = kind;
      if (kind === "artifacts") {
        // changes page: probe git availability (forced - activation is rare)
        void this.refreshChangesSource(true);
      }
      if (kind === "conversations") {
        void this.loadConversations(true);
      } else if (kind === "work-records") {
        void import("./workRecords").then(({ useWorkRecordsStore }) => {
          const records = useWorkRecordsStore();
          if (this.workspace) void records.load(this.workspace);
        });
      } else if (kind === "services") {
        void import("./runtime").then(({ useRuntimeStore }) =>
          useRuntimeStore().refreshWebServices());
      }
    },

    async loadConversations(force = false, silent = false) {
      if (!this.workspace) return;
      if (this.conversationsLoading && !force) return;
      if (!force && this.conversations.length > 0) return;
      // D-14: background refreshes (the real-time session push) pass silent so
      // the sidebar never flashes "loading" every few seconds; the old list
      // stays visible until the fresh one arrives.
      if (!silent) this.conversationsLoading = true;
      this.conversationsError = null;
      const workspace = this.workspace;
      const request = ++this.listGeneration;
      const current = () => request === this.listGeneration && workspace === this.workspace;
      try {
        const result = await conversationList(workspace);
        if (!current()) return;
        this.conversations = result.conversations;
        this.conversationInputDegraded = !!result.input_degraded;
        this.conversationPagingDegraded = !!result.paging_degraded;
        if (!result.paging_degraded && result.conversations.some(c => c.scan_cursor)) {
          void this.resolveTitles(current);
        }
      } catch (e) {
        if (current()) this.conversationsError = String(e);
      } finally {
        if (current()) this.conversationsLoading = false;
      }
    },

    async resolveTitles(current: () => boolean): Promise<void> {
      for (const item of this.conversations) {
        let cursor = item.scan_cursor;
        while (cursor && current()) {
          try {
            const page = await this.readConversationPage(item.conversation_id, item.agent, 1, undefined, { cursor });
            if (!current()) return;
            if (page.stale) return this.loadConversations(true, true);
            if (page.paging_degraded) {
              this.conversationPagingDegraded = true;
              break;
            }
            if (!page.summary) {
              item.scan_cursor = undefined;
              break;
            }
            const summary = page.summary;
            if (summary.revision !== item.revision || summary.scan_cursor === cursor) break;
            cursor = summary.scan_cursor;
            item.scan_cursor = cursor;
            if (summary.title && summary.title !== "(无法读取)") {
              item.title = summary.title;
              item.title_cursor = summary.title_cursor;
              item.title_key = summary.title_key;
              if (this.conversationViewer?.conversationId === item.conversation_id
                  && this.conversationViewer.agent === item.agent) this.conversationViewer.title = item.title;
            }
          } catch (e) {
            if (current()) this.conversationsError = String(e);
            break;
          }
        }
      }
    },

    /** 批 2 聊天式 UI: open the read-only transcript viewer overlay. */
    openConversationViewer(agent: "claude" | "codex", conversationId: string, title: string) {
      this.conversationViewer = { agent, conversationId, title };
    },

    closeConversationViewer() {
      this.conversationViewer = null;
    },

    async exportConversation(agent: "claude" | "codex", id: string, title: string) {
      if (!this.workspace) throw new Error("No active workspace");
      return conversationExportMarkdown(this.workspace, id, agent, title);
    },

    /** 批 2 聊天式 UI: captured read through the viewer (the component must
     *  not import lib/ipc directly — front-end layer contract F-A01). */
    async readConversationPage(conversationId: string, agent: "claude" | "codex",
                               tail?: number, before?: number,
                               options: { cursor?: string; signal?: AbortSignal } = {}) {
      if (!this.workspace) throw new Error("no workspace");
      const { signal, cursor } = options;
      signal?.throwIfAborted();
      const id = crypto.randomUUID();
      const cancel = () => { void conversationCancel(id).catch(() => {}); };
      signal?.addEventListener("abort", cancel, { once: true });
      try {
        const workspace = this.workspace;
        const page = await conversationRead(workspace, conversationId, agent, tail, before, cursor, id);
        if (workspace === this.workspace && !signal?.aborted) {
          this.conversationInputDegraded ||= !!page.input_degraded;
          this.conversationPagingDegraded ||= !!page.paging_degraded;
        }
        return page;
      } finally {
        signal?.removeEventListener("abort", cancel);
      }
    },

    /** Two-call resume orchestration (design §1c): preflight FIRST — its
     *  failure keeps the current layout (no tab/pane/Channel) and surfaces
     *  an inline row error; success hands off to createTab, which threads
     *  the id through openPane → open_session → wrapper `--resume-id`.
     *  Returns true when the resume tab was created. */
    async resumeConversation(c: ConversationSummary, forkSession = false): Promise<boolean> {
      if (!this.workspace || c.resumable === false) return false;
      const requestWorkspace = this.workspace;
      const pendingKey = `${requestWorkspace}:${c.agent}:${c.conversation_id}`;
      if (this.resumePending[pendingKey]) return false;
      this.resumePending[pendingKey] = true;
      delete this.resumeErrors[c.conversation_id];
      try {
        await conversationPreflight(this.workspace, c.conversation_id, c.agent);
        const { useRuntimeStore } = await import("./runtime");
        const runtime = useRuntimeStore();
        if (this.workspace !== requestWorkspace || runtime.workspace !== requestWorkspace) return false;
        await runtime.prepareConversationResume();
        if (this.workspace !== requestWorkspace || runtime.workspace !== requestWorkspace) return false;
        const live = !forkSession ? runtime.findLiveResumeTab?.(c.conversation_id) : null;
        if (live) {
          const matching = Object.entries(live.panes).find(([, pane]) =>
            pane.resumeConversationId === c.conversation_id && !pane.resumeForkSession &&
            ["running", "starting"].includes(pane.sessionState));
          runtime.activateTab(live.tabId);
          if (matching) runtime.setActivePane(live.tabId, matching[0]);
          return true;
        }
        const recoverable = !forkSession ? runtime.findRecoverableResumePane?.(c.conversation_id) : null;
        if (recoverable) {
          runtime.setActivePane(recoverable.tabId, recoverable.paneId);
          runtime.openTab(recoverable.tabId, c.conversation_id);
          return true;
        }
        const created = runtime.createTab(c.agent, c.conversation_id, forkSession);
        if (!created) this.resumeErrors[c.conversation_id] = i18n.global.t("history.viewer.tabLimit");
        return created !== null;
      } catch (e) {
        // WorkbenchError serializes { code, message }; prefer its message.
        const msg =
          e && typeof e === "object" && "message" in e
            ? String((e as { message?: unknown }).message)
            : String(e);
        if (this.workspace === requestWorkspace) this.resumeErrors[c.conversation_id] = msg;
        return false;
      } finally {
        delete this.resumePending[pendingKey];
      }
    },

    /** Rename a conversation (手测反馈 #2): persists a title override in the
     *  workspace runtime dir (the CLI owns the storage) and refreshes. */
    async renameConversation(c: ConversationSummary, title: string): Promise<void> {
      if (!this.workspace) return;
      if (this.historyReadOnly) return;
      await conversationRename(this.workspace, c.conversation_id, c.agent, title);
      await this.loadConversations(true);
    },

    /** Delete a conversation after the UI's confirm dialog; the list
     *  refreshes so the row disappears immediately (手测反馈 #4). */
    async deleteConversation(c: ConversationSummary): Promise<void> {
      if (!this.workspace) return;
      if (this.historyReadOnly) return;
      delete this.resumeErrors[c.conversation_id];
      await conversationDelete(this.workspace, c.conversation_id, c.agent);
      await this.loadConversations(true);
    },

    // --- file actions (containment enforced in Rust) ---

    async openFile(relativePath: string) {
      if (!this.workspace) return;
      await workspaceOpen(this.workspace, relativePath);
    },

    async readRecordImage(relativePath: string, workspace?: string): Promise<string> {
      const root = workspace ?? this.workspace;
      if (!root) throw new Error("no workspace");
      return workspaceReadImage(root, relativePath);
    },

    async readRecordWebImage(url: string): Promise<string> {
      return recordWebImage(url);
    },

    async openRecordLink(url: string, workspace: string): Promise<void> {
      const link = recordLink(url, workspace);
      if (!link || link.kind === "anchor") throw new Error(i18n.global.t("history.viewer.linkUnavailable"));
      if (link.kind === "web") await openUrl(link.url);
      else await workspaceOpen(workspace, link.path);
    },

    async missingRecordPaths(workspace: string, paths: string[]) {
      const parents = new Map<string, Set<string>>();
      const missing = new Set<string>();
      for (const path of paths) {
        const parent = parentDirOf(path);
        if (!parents.has(parent)) parents.set(parent, new Set());
        parents.get(parent)!.add(path);
      }
      for (const [parent, wanted] of parents) {
        let cursor: string | null = null;
        try {
          do {
            const page: WorkspaceListResult = await workspaceList(workspace, parent, cursor, true);
            for (const node of page.nodes) wanted.delete(node.relative_path);
            if (page.truncated && !page.next_cursor) break;
            cursor = page.next_cursor;
            if (!cursor) for (const path of wanted) missing.add(path);
          } while (cursor && wanted.size);
        } catch (e) {
          // b7 (D-6): a directory the backend reports as gone/invalid cannot
          // hold an openable file; mark the remaining paths missing so the
          // preview removes the hyperlink. Transient failures stay clickable
          // so the reader can retry.
          if (isWorkspaceGoneError(e)) {
            for (const path of wanted) missing.add(path);
          }
        }
      }
      return missing;
    },

    async copyRecordText(text: string): Promise<void> { await writeText(text); },

  /** Delete one contained file/dir. The UI batches and aggregates failures. */
  async deleteEntry(relativePath: string): Promise<WorkspaceMutationResult> {
    if (!this.workspace) throw { code: "WB_ERR_WORKSPACE_INVALID" };
    const result = await workspaceDeleteEntry(this.workspace, relativePath);
    const parent = parentDirOf(relativePath);
    delete this.tree[relativePath];
    this.expanded.delete(relativePath);
    delete this.nextCursors[relativePath];
    for (const path of Object.keys(this.unattributed)) {
      if (path === relativePath || path.startsWith(`${relativePath}/`)) delete this.unattributed[path];
    }
    await this.loadDir(parent, true);
    return result;
  },

    async revealFile(relativePath: string) {
      if (!this.workspace) return;
      await workspaceReveal(this.workspace, relativePath);
    },

    async copyPath(relativePath: string): Promise<string> {
      if (!this.workspace) return "";
      const result = await workspaceCopyPath(this.workspace, relativePath);
      return result.absolute_path;
    },


    // --- Stage 11 (11c): contained mutations + in-app clipboard ---
    // All actions re-check `workspace`, let Rust validate again, then do a
    // directed refresh of the affected parent directory. The watcher stays a
    // supplementary signal (02 §3, 05 §2).

    /** Copy selected entries into the app clipboard and, for local Windows
     *  workspaces, the native CF_HDROP clipboard. The app list remains a
     *  controlled fallback; Explorer compatibility is never faked. */
    async setClipboardEntries(entries: ExplorerClipboardEntry[]) {
      if (!this.workspace || entries.length === 0) return;
      this.clipboardGeneration += 1;
      let explorerCompatible = false;
      try {
        const result = await workspaceCopyEntriesToSystemClipboard(
          this.workspace,
          entries.map((entry) => entry.relativePath),
        );
        explorerCompatible = result.explorer_compatible;
      } catch {
        // Remote/non-Windows/native-failure falls through to the contained
        // app clipboard; `explorerCompatible` stays false.
      }
      this.clipboard = {
        workspace: this.workspace,
        entries,
        generation: this.clipboardGeneration,
        explorerCompatible,
      };
    },

    /** True when the clipboard holds a pasteable entry for THIS workspace. */
    canPaste(): boolean {
      const c = this.clipboard;
      return !!c && !!this.workspace && c.workspace === this.workspace && c.entries.length > 0;
    },

    /** Paste through native CF_HDROP when present; otherwise contained app
     *  paths. Both legs revalidate every source and destination in Rust. */
    async pasteEntry(destinationDir: string): Promise<WorkspaceBatchResult> {
      const c = this.clipboard;
      if (!c || !this.workspace || c.workspace !== this.workspace) {
        throw { code: "WB_ERR_WORKSPACE_INVALID" };
      }
      if (c.explorerCompatible) {
        const result = await workspacePasteSystemClipboard(this.workspace, destinationDir);
        await this.loadDir(destinationDir, true);
        return result;
      }
      const result = await workspacePasteEntries(
        this.workspace,
        c.entries.map((entry) => entry.relativePath),
        destinationDir,
      );
      await this.loadDir(destinationDir, true);
      return result;
    },

    /** Create an empty file or a directory in `relativeDir`. */
    async createEntry(
      relativeDir: string,
      name: string,
      isDir: boolean,
    ): Promise<WorkspaceMutationResult> {
      if (!this.workspace) throw { code: "WB_ERR_WORKSPACE_INVALID" };
      const result = isDir
        ? await workspaceCreateDir(this.workspace, relativeDir, name)
        : await workspaceCreateFile(this.workspace, relativeDir, name);
      await this.loadDir(relativeDir, true);
      return result;
    },

    /** Rename an entry inside its own parent directory. Directory caches and
     *  expansion state move to the new key (children reload lazily). */
    async moveEntry(relativePath: string, destinationDir: string) {
      if (!this.workspace) throw { code: "WB_ERR_WORKSPACE_INVALID" };
      await workspaceMove(this.workspace, relativePath, destinationDir);
      delete this.tree[relativePath];
      this.expanded.delete(relativePath);
      await this.loadDir(parentDirOf(relativePath), true);
      await this.loadDir(destinationDir, true);
    },
    async renameEntry(relativePath: string, newName: string): Promise<WorkspaceMutationResult> {
      if (!this.workspace) throw { code: "WB_ERR_WORKSPACE_INVALID" };
      const result = await workspaceRename(this.workspace, relativePath, newName);
      const parent = parentDirOf(relativePath);
      if (result.kind === "dir") {
        // Re-key the renamed dir's cached subtree/expanded/unattributed state;
        // a stale `tree[old]` would render phantom rows on next expansion.
        delete this.tree[relativePath];
        delete this.nextCursors[relativePath];
        delete this.truncatedDirs[relativePath];
        if (this.expanded.has(relativePath)) {
          this.expanded.delete(relativePath);
          this.expanded.add(result.relative_path);
          await this.loadDir(result.relative_path);
        }
        const movedUnattributed: Record<string, string> = {};
        for (const [path, change] of Object.entries(this.unattributed)) {
          if (path === relativePath || path.startsWith(`${relativePath}/`)) {
            delete this.unattributed[path];
            const next = `${result.relative_path}${path.slice(relativePath.length)}`;
            movedUnattributed[next] = change;
          }
        }
        Object.assign(this.unattributed, movedUnattributed);
      }
      await this.loadDir(parent, true);
      return result;
    },
  },
});
