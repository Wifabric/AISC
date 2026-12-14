<script setup lang="ts">
/**
 * Workspace Explorer + Agent Artifacts.
 *
 * Stage 3 (3c, WX-01/02): lazy tree, containment-enforced file actions and
 * the merged artifact index.
 *
 * Stage 11 (11c): VS Code-style operations — single-click selects (files no
 * longer preview, D11-01; D-11 (2.1.13) removed the artifacts click-to-
 * D11-16), double-click/Enter opens, dir click toggles; toolbar keeps a single
 * refresh bound to the ACTIVE panel (2.2.0 b5 / D-4: new-file and new-folder
 * buttons removed; create stays on context menus); target-aware context
 * menus (root/dir/file); inline create/rename name input with instant
 * validation and error-preserving conflicts (D11-06); in-app copy/paste
 * clipboard (D11-02/03). All mutations run through the Rust containment
 * gate (D11-04); the frontend only ever passes relative paths.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type ComponentPublicInstance } from "vue";
import { useI18n } from "vue-i18n";
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { errorCodeOf, useWorkspaceExplorerStore, workspaceErrorI18n } from "../../stores/workspaceExplorer";
import { useRuntimeStore } from "../../stores/runtime";
import { WORKSPACE_PATH_MIME } from "../../lib/workspaceDnd";
import { buildSearchMatcher } from "../../lib/search";
import { buildChangeTree, gitTypeOf, subtreeBadge, type ChangeTreeNode } from "./changesTree";
import { setExplorerCollapsed } from "../../lib/panelLayout";
import { validateBasename } from "./basename";
import ChangeBadge from "./ChangeBadge.vue";
import WorkRecordsView from "./WorkRecordsView.vue";
import CcSwitchUiTab from "../ccswitch/CcSwitchUiTab.vue";
import ExtensionsView from "./ExtensionsView.vue";
import HostToolsServicePanel from "./HostToolsServicePanel.vue";
import ConversationsPane from "./ConversationsPane.vue";
import TypeIcon from "./TypeIcon.vue";
import type { WorkspaceNode } from "../../types";
import DirBrowser from "../../components/DirBrowser.vue";
import { useSettingsStore } from "../../stores/settings";
import { useWorkspacesStore } from "../../stores/workspaces";

const { t } = useI18n();
const explorer = useWorkspaceExplorerStore();
const runtime = useRuntimeStore();
const settings = useSettingsStore();
const wsStore = useWorkspacesStore();
// D-20 subitem 4: the toolbar refresh drives the Provider pane.
const providersTab = ref<InstanceType<typeof CcSwitchUiTab> | null>(null);

const selectedPaths = ref<string[]>([]);
const selectionAnchor = ref<string | null>(null);
/** Roving focus index into `visibleNodes` (APG tree pattern). */
const focusIndex = ref(-1);

type BatchFailureView = { path: string; code: string; detail: string };
const batchReport = ref<{
  titleKey: string;
  succeeded: string[];
  failures: BatchFailureView[];
} | null>(null);
const pendingDelete = ref<{ paths: string[] } | null>(null);

// --- Stage 11: target-aware context menu ---

type MenuTarget =
  | { kind: "root" }
  | { kind: "dir"; relativePath: string }
  /** `renamable`: the row exists in the loaded tree, so the inline rename
   *  input has a row to replace. Artifact-panel rows may not be loaded. */
  | { kind: "file"; relativePath: string; renamable: boolean };

interface MenuAction {
  id: string;
  label: string;
  disabled?: boolean;
  /** Disabled reason (tooltip / a11y) — a disabled item must still explain
   *  itself instead of silently doing nothing (03 §3). */
  reason?: string;
  run: () => void;
}

const menu = ref<{ target: MenuTarget; x: number; y: number } | null>(null);

// --- Stage 11: transient status feedback (bottom-right chip) ---

const status = ref<{ key: string; params?: Record<string, string>; tone: "ok" | "warn" } | null>(null);
let statusTimer: number | null = null;

function flash(key: string, params?: Record<string, string>, tone: "ok" | "warn" = "ok") {
  status.value = { key, params, tone };
  if (statusTimer !== null) window.clearTimeout(statusTimer);
  statusTimer = window.setTimeout(() => (status.value = null), 2200);
}

/** Stable WB_ERR_* code → i18n key (UI never parses message text, 06 §2). */
function showBatchResult(
  titleKey: string,
  succeeded: string[],
  failures: BatchFailureView[],
): boolean {
  if (failures.length === 0) return true;
  batchReport.value = { titleKey, succeeded, failures };
  return false;
}

function errorI18nKey(e: unknown): string {
  return workspaceErrorI18n(e);
}

// --- Stage 11: inline create/rename name input (D11-06) ---

type Pending =
  | { mode: "create"; isDir: boolean; parentDir: string }
  | { mode: "rename"; relativePath: string; isDir: boolean };

const pending = ref<Pending | null>(null);
const pendingName = ref("");
/** i18n key under `explorer.nameError.*` / `explorer.error.*`; null = valid. */
const pendingError = ref<string | null>(null);
const nameInputEl = ref<HTMLInputElement | null>(null);

/** Function ref (NOT a string ref): inside a v-for a string ref collects an
 *  ARRAY of elements, but only one naming input ever mounts at a time — the
 *  function ref hands us that single element (or null on unmount). */
function setNameInputEl(el: Element | ComponentPublicInstance | null) {
  nameInputEl.value = (el as HTMLInputElement | null) ?? null;
}

const artifactFilter = computed(() => explorer.activeKind);

// --- v2.1.7 S5c: shared top search + artifacts kind filter/collapse ---
/** One search box above both panels (VSCode-style). Empty = no filtering. */
const panelSearch = ref("");
const searchQuery = computed(() => panelSearch.value.trim().toLowerCase());
/** S5c r2/r3: the matcher now lives in lib/search.ts (shared with the F2-B
 *  browse dialog); semantics unchanged — substring > subsequence, `/re/`
 * explicit regex, invalid patterns fall back to literal. */
const searchMatcher = computed<((hay: string) => 0 | 1 | 2) | null>(() =>
  buildSearchMatcher(panelSearch.value));
const searchPlaceholder = computed(() =>
  explorer.activeKind === "artifacts"
    ? t("explorer.searchArtifacts")
    : t("explorer.searchFiles"),
);
/** Flat match list over EVERY loaded directory (not just expanded ones) —
 *  a query must find a file even inside a collapsed-but-loaded folder. */
const searchMatches = computed(() => {
  const matcher = searchMatcher.value;
  if (artifactFilter.value !== "explorer" || matcher === null) return [];
  const seen = new Set<string>();
  const out: Array<{ relative_path: string; name: string; kind: "file" | "dir"; rank: number }> = [];
  for (const nodes of Object.values(explorer.tree)) {
    for (const n of nodes) {
      if (seen.has(n.relative_path)) continue;
      const rank = Math.max(
        matcher(n.name.toLowerCase()),
        matcher(n.relative_path.toLowerCase()),
      );
      if (rank > 0) {
        seen.add(n.relative_path);
        out.push({ relative_path: n.relative_path, name: n.name, kind: n.kind, rank });
      }
    }
  }
  // Substring/regex matches before subsequence; then alphabetical.
  out.sort(
    (a, b) => b.rank - a.rank || a.relative_path.localeCompare(b.relative_path),
  );
  return out;
});
/** v2.1.13 (D-6): dual-source changes rows. Git source (local repo + host
  git) shows `git status` entries; the watcher fallback keeps the historical
  session-log semantics. Tree grouping is presentation only - the v2.1.9-cut
  attribution taxonomy stays cut. Filter: the shared search matcher
  (substring > subsequence fuzzy, `/regex/` for patterns). */
const changeRows = computed(() => {
  if (explorer.changesSource === "git") {
    return explorer.gitEntries.map((e) => ({
      path: e.path,
      type: gitTypeOf(e.x, e.y),
      renameFrom: e.renameFrom,
    }));
  }
  const matcher = searchMatcher.value;
  const rows = explorer.unattributedEntries;
  if (matcher === null) {
    return rows.map((e) => ({ path: e.relative_path, type: e.change_type }));
  }
  return rows.filter((e) => matcher(e.relative_path.toLowerCase()) > 0)
    .map((e) => ({ path: e.relative_path, type: e.change_type }));
});
const searchActive = computed(() => searchQuery.value.trim().length > 0);
const changesTree = computed(() => {
  const matcher = searchMatcher.value;
  const filter = matcher === null ? null : (p: string) => matcher(p) > 0;
  return buildChangeTree(changeRows.value, filter);
});
/** Flattened (expanded-only) render rows - same idiom as the file tree. */
const changeExpanded = ref(new Set<string>());
function toggleChangeDir(node: ChangeTreeNode): void {
  const next = new Set(changeExpanded.value);
  if (next.has(node.path)) next.delete(node.path);
  else next.add(node.path);
  changeExpanded.value = next;
}
const changeTreeRows = computed(() => {
  const out: Array<{ node: ChangeTreeNode; depth: number }> = [];
  const visit = (nodes: ChangeTreeNode[], depth: number) => {
    for (const n of nodes) {
      out.push({ node: n, depth });
      // a search auto-expands: matches must be visible (vscode SCM behavior)
      if (n.dir && (searchActive.value || changeExpanded.value.has(n.path))) visit(n.children, depth + 1);
    }
  };
  visit(changesTree.value, 0);
  return out;
});
const changeSourceLabel = computed(() =>
  explorer.changesSource === "git"
    ? t("changes.source.git", { branch: explorer.gitBranch, n: changeRows.value.length })
    : t("changes.source.watcher", { n: changeRows.value.length }));
function onRowClick(node: ChangeTreeNode): void {
  if (node.dir) {
    toggleChangeDir(node);
    return;
  }
  // 2.1.13 hand-test: click selects only - no diff pane on click (user ruling).
  onArtifactSelect(node.path);
}
function subtreeCount(node: ChangeTreeNode): number {
  return subtreeBadge(node).count;
}
function dirOf(p: string): string {
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  return i === -1 ? "" : p.slice(0, i);
}

// --- svc-4+: Web services tab (parallel to files/artifacts) ---

const servicesSupported = computed(() => runtime.capability?.runtime_services ?? false);
const registeredServices = computed(() => [...(runtime.webServices?.services ?? [])].sort((a, b) => a.port - b.port));

/** P2-3 手测 r2: the header titles itself with the ACTIVE view's name. */
const TITLE_KEY: Record<string, string> = {
  explorer: "explorer.tab.files",
  "work-records": "explorer.tab.workRecords",
  artifacts: "explorer.tab.artifacts",
  services: "explorer.tab.services",
  providers: "explorer.tab.providers",
  extensions: "explorer.tab.extensions",
};

const WEB_REASON_KEY: Record<string, string> = {
  legacy_runtime: "sidebar.webReason.legacy_runtime",
  runtime_not_running: "sidebar.webReason.runtime_not_running",
  gateway_unreachable: "sidebar.webReason.gateway_unreachable",
  docker_unavailable: "sidebar.webReason.docker_unavailable",
  no_mapping: "sidebar.webReason.no_mapping",
};
const gatewayReasonText = computed(() => {
  const reason = runtime.webServices?.gateway.reason;
  return reason ? t(WEB_REASON_KEY[reason] ?? "sidebar.webReason.no_mapping") : null;
});

function serviceLabel(port: number, name: string): string {
  return name.trim() || t("sidebar.servicePort", { port });
}

/** Copy the openable service URL (tunnel-local for remote) via the backend
 * resolver — A-G11-3: same clipboard plugin everywhere. */
async function copyServiceUrl(port: number) {
  const url = await runtime.resolveWebServiceUrl(port);
  if (!url) return;
  try {
    await writeText(url);
    flash("explorer.status.urlCopied");
  } catch {
    /* clipboard unavailable */
  }
}

let pollTimer: number | null = null;

onMounted(() => {
  if (runtime.workspace) {
    if (explorer.workspace !== runtime.workspace) {
      explorer.setWorkspace(runtime.workspace);
    }
    // Always refresh on open: the Explorer may have been hidden while the
    // agent created files, so cached tree/artifacts can be stale.
    void explorer.refreshRoot();
  }

  // Native watcher is the primary realtime path. Polling is a fallback for
  // platforms where notify events are delayed or not delivered reliably; the
  // directory diff in loadDir makes this a cheap no-op when nothing changed.
  pollTimer = window.setInterval(() => {
    if (document.visibilityState === "visible") {
      void explorer.pollLoadedDirs();
    }
  }, 1500);
});

onBeforeUnmount(() => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
});

// The workspace may arrive asynchronously after mount (startup negotiation);
// initialize as soon as it is set so the Explorer never shows an empty tree.
watch(
  () => runtime.workspace,
  (ws) => {
    if (!ws) return;
    // b14 race: App's watcher may set explorer.workspace first. This
    // component can also mount before runtime.workspace exists, so its
    // onMounted load is skipped. The runtime transition must ALWAYS own one
    // root refresh; otherwise the first remote tree stays empty until manual
    // refresh.
    if (explorer.workspace !== ws) explorer.setWorkspace(ws);
    void explorer.refreshRoot();
  },
);

// A workspace switch invalidates every row-relative UI state: selection,
// pending input, menu and roving focus must not survive into the new tree
// (06 §3: any new state must say how it is cleaned on workspace switch).
watch(
  () => explorer.workspace,
  () => {
    selectedPaths.value = [];
    selectionAnchor.value = null;
    batchReport.value = null;
    pendingDelete.value = null;
    pending.value = null;
    pendingError.value = null;
    menu.value = null;
    focusIndex.value = -1;
  },
);


function isExpanded(node: WorkspaceNode): boolean {
  return explorer.isExpanded(node.relative_path);
}

/** Tree depth for indentation: number of path segments below the workspace root. */
function depthOf(node: WorkspaceNode): number {
  if (!node.relative_path) return 0;
  return node.relative_path.split("/").length - 1;
}

function parentOf(relativePath: string): string {
  const idx = relativePath.lastIndexOf("/");
  return idx >= 0 ? relativePath.slice(0, idx) : "";
}

/** Stage 11 (D11-01): single click SELECTS. Files no longer preview; dirs
 *  toggle. The Artifacts panel keeps click-to-preview (D11-16). */
function onSelect(node: WorkspaceNode, event?: MouseEvent) {
  menu.value = null;
  focusPath(node.relative_path);
  const rows = explorer.visibleNodes;
  if (event?.shiftKey) {
    const from = rows.findIndex((row) => row.relative_path === (selectionAnchor.value ?? node.relative_path));
    const to = rows.findIndex((row) => row.relative_path === node.relative_path);
    if (from >= 0 && to >= 0) {
      const [start, end] = from < to ? [from, to] : [to, from];
      selectedPaths.value = rows.slice(start, end + 1).map((row) => row.relative_path);
      return;
    }
  }
  if (event?.ctrlKey || event?.metaKey) {
    const next = new Set(selectedPaths.value);
    if (next.has(node.relative_path)) next.delete(node.relative_path);
    else next.add(node.relative_path);
    selectedPaths.value = rows.filter((row) => next.has(row.relative_path)).map((row) => row.relative_path);
    selectionAnchor.value = node.relative_path;
    return;
  }
  selectedPaths.value = [node.relative_path];
  selectionAnchor.value = node.relative_path;
  if (node.kind === "dir") void explorer.toggleDir(node.relative_path);
}

function isSelected(relativePath: string): boolean {
  return selectedPaths.value.includes(relativePath);
}

function selectedRows(): WorkspaceNode[] {
  const chosen = new Set(selectedPaths.value);
  return explorer.visibleNodes.filter((row) => chosen.has(row.relative_path));
}

function contextSelection(node: WorkspaceNode): WorkspaceNode[] {
  return isSelected(node.relative_path) ? selectedRows() : [node];
}

function clearMissingSelection() {
  const present = new Set(explorer.visibleNodes.map((row) => row.relative_path));
  selectedPaths.value = selectedPaths.value.filter((path) => present.has(path));
}

watch(
  () => explorer.visibleNodes.map((row) => row.relative_path).join("\n"),
  clearMissingSelection,
);

/** Double-click / Enter: files open with the system app, dirs toggle. A
 *  failed open (file vanished externally, no association) surfaces as the
 *  transient error chip instead of an unhandled rejection. */
function onOpen(node: WorkspaceNode) {
  if (node.kind === "dir") {
    void explorer.toggleDir(node.relative_path);
    return;
  }
  void explorer.openFile(node.relative_path).catch((e) => {
    flash(errorI18nKey(e), undefined, "warn");
  });
}

async function copyRelativePath(relativePath: string) {
  const abs = await explorer.copyPath(relativePath);
  if (abs) {
    try {
      await writeText(abs);
    } catch {
      // clipboard unavailable; keep the copied feedback but do not crash
    }
    flash("explorer.status.copiedPath");
  }
}

/** Copy FILE/FOLDER action: only the in-app Explorer clipboard is touched —
 *  the OS text clipboard is reserved for copy-PATH (D11-02). */
async function copyEntriesToClipboard(nodes: WorkspaceNode[]) {
  if (nodes.length === 0 || !explorer.workspace) return;
  const entries = nodes.map((node) => ({ relativePath: node.relative_path, kind: node.kind }));
  await explorer.setClipboardEntries(entries);
  flash("explorer.status.copiedEntries", { count: String(entries.length) });
}

/** Resolve a node by relative path across loaded tree levels. */
function nodeOf(rel: string): WorkspaceNode | null {
  for (const list of Object.values(explorer.tree)) {
    const hit = list.find((n) => n.relative_path === rel);
    if (hit) return hit;
  }
  return null;
}

// --- Stage 11 (11d): drag a FILE row into the terminal (D11-09/10) ---
// The payload is ONLY the workspace-relative path under the controlled MIME;
// the container-path mapping and quoting happen at the terminal drop edge.

const draggingPath = ref<string | null>(null);
let cancelPointerMove: (() => void) | undefined;
let suppressMoveClick = false;
// WebView native HTML dragging is unreliable on Windows. Track single-entry
// drags with pointers; terminal drops reuse the controlled relative-path MIME.
function onMovePointerDown(node: WorkspaceNode, event: PointerEvent) {
  if (event.button !== 0 || (event.target as HTMLElement).closest('input, button')) return;
  cancelPointerMove?.();
  if (contextSelection(node).length !== 1) return;
  event.preventDefault();
  const sourceTree = (event.currentTarget as HTMLElement).closest('[role="tree"]');
  const { clientX: startX, clientY: startY, pointerId } = event;
  let moved = false;
  const move = (e: PointerEvent) => {
    if (e.pointerId !== pointerId || Math.hypot(e.clientX - startX, e.clientY - startY) < 6) return;
    moved = true;
    e.preventDefault();
    draggingPath.value = node.relative_path;
  };
  const cleanup = () => {
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', up);
    window.removeEventListener('pointercancel', cancel);
    window.removeEventListener('blur', cleanup);
    cancelPointerMove = undefined;
    draggingPath.value = null;
  };
  const up = (e: PointerEvent) => {
    if (e.pointerId !== pointerId) return;
    const hit = document.elementFromPoint(e.clientX, e.clientY);
    const row = hit?.closest<HTMLElement>('.explorer-row[data-kind="dir"]');
    if (moved) {
      suppressMoveClick = true;
      setTimeout(() => { suppressMoveClick = false; }, 0);
      if (row?.closest('[role="tree"]') === sourceTree && row?.dataset.path) {
        void moveTo(node.relative_path, row.dataset.path);
      } else {
        const terminal = hit?.closest<HTMLElement>('.terminal');
        if (terminal) {
          const dataTransfer = new DataTransfer();
          dataTransfer.setData(WORKSPACE_PATH_MIME, node.relative_path);
          terminal.dispatchEvent(new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }));
        }
      }
    }
    cleanup();
  };
  const cancel = (e: PointerEvent) => { if (e.pointerId === pointerId) cleanup(); };
  cancelPointerMove = cleanup;
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);
  window.addEventListener('pointercancel', cancel);
  window.addEventListener('blur', cleanup);
}
onBeforeUnmount(() => cancelPointerMove?.());
const moveSource = ref<string | null>(null);
const revealBrowseOpen = ref(false);
const revealBrowseInitial = ref<string | undefined>(undefined);

function beginMove(path: string) {
  menu.value = null;
  moveSource.value = path;
}
async function moveTo(source: string | null, dir: string) {
  if (!source || source === dir || dir.startsWith(source + "/") || parentOf(source) === dir) return;
  try {
    await explorer.moveEntry(source, dir);
    moveSource.value = null;
  } catch (error) {
    flash(errorI18nKey(error), undefined, "warn");
  }
}
function onMoveConfirm(dir: string) {
  if (moveSource.value == null) return;
  const source = moveSource.value;
  moveSource.value = null;
  void moveTo(source, dir);
}

/** Workspace-relative directory page for the move dialog ("" = root).
 *  Listing goes through the explorer store (store-routed per the layer
 *  contract): loadDir populates `tree[dir]`, which the page reads. */
async function listWorkspaceDir(path: string | undefined, includeHidden: boolean) {
  const dir = path ?? "";
  await explorer.loadDir(dir);
  if (explorer.errors[dir]) throw new Error(explorer.errors[dir]);
  const nodes = explorer.tree[dir] ?? [];
  return {
    cwd: dir,
    root: "",
    entries: nodes
      .filter((n) => n.kind === "dir" && (includeHidden || !n.name.startsWith(".")))
      .map((n) => ({ name: n.name, isDir: true })),
  };
}

/** Absolute remote directory page for the remote "show in file manager". */
async function listRemoteDir(path: string | undefined, includeHidden: boolean) {
  const r = await wsStore.browseRemote(path, includeHidden);
  if (!r) throw new Error(wsStore.browseError ?? "browse failed");
  return r;
}

function onDragStart(node: WorkspaceNode, e: DragEvent) {
  cancelPointerMove?.();
  if (!e.dataTransfer) {
    e.preventDefault();
    return;
  }
  const rows = contextSelection(node).filter((row) => row.kind === "file" || row.kind === "dir");
  if (rows.length === 0) {
    e.preventDefault();
    return;
  }
  e.dataTransfer.setData(WORKSPACE_PATH_MIME, rows.map((row) => row.relative_path).join("\n"));
  e.dataTransfer.effectAllowed = "copyMove";
  draggingPath.value = rows.length === 1 ? node.relative_path : null;
}

function onDragEnd() {
  draggingPath.value = null;
}

function pasteTargetDir(): string {
  const rows = selectedRows();
  if (rows.length === 0) return "";
  if (rows.length === 1 && rows[0].kind === "dir") return rows[0].relative_path;
  const parents = new Set(rows.map((row) => parentOf(row.relative_path)));
  return parents.size === 1 ? [...parents][0] : "";
}

// --- create / rename flows ---

/** Segment count of a relative dir ("" = 0). */
function segments(dir: string): number {
  return dir === "" ? 0 : dir.split("/").length;
}

/** Indent for the create input: one level below the target dir. */
const createIndentPx = computed(() => {
  if (pending.value?.mode === "create") {
    return 8 + (segments(pending.value.parentDir) + 1) * 16;
  }
  return 24;
});

async function beginCreate(isDir: boolean, parentDir: string) {
  if (!runtime.workspace) return;
  menu.value = null;
  // Expand (and list) the target dir first so the input row lands inside a
  // visible subtree; the root is always visible.
  if (parentDir !== "") {
    if (!explorer.isExpanded(parentDir)) {
      await explorer.toggleDir(parentDir);
    }
    if (!explorer.tree[parentDir]) {
      await explorer.loadDir(parentDir, true);
    }
  }
  pending.value = { mode: "create", isDir, parentDir };
  pendingName.value = "";
  pendingError.value = null;
  await focusNameInput(true);
}

async function beginRename(relativePath: string) {
  const node = nodeOf(relativePath);
  if (!node) return; // rename needs a loaded row to host the inline input
  menu.value = null;
  selectedPaths.value = [relativePath];
  selectionAnchor.value = relativePath;
  pending.value = { mode: "rename", relativePath, isDir: node.kind === "dir" };
  pendingName.value = node.name;
  pendingError.value = null;
  await focusNameInput(false);
}

async function focusNameInput(selectAll: boolean) {
  await nextTick();
  const el = nameInputEl.value;
  if (!el) return;
  el.focus();
  if (selectAll) {
    el.select();
    return;
  }
  // Rename: select the basename, keep the extension (VS Code convention).
  const dot = el.value.lastIndexOf(".");
  el.setSelectionRange(0, dot > 0 ? dot : el.value.length);
}

/** An alert below the last visible row can be clipped by explorer-body.
 * Reveal it after rendering and (for backend errors) restoring input focus. */
async function revealNameError() {
  await nextTick();
  nameInputEl.value?.parentElement
    ?.querySelector<HTMLElement>(".name-error")
    ?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

/** Instant frontend validation (Rust re-validates on submit, D11-22). */
function onNameInput() {
  pendingError.value = (() => {
    const err = validateBasename(pendingName.value);
    return err ? `explorer.nameError.${err}` : null;
  })();
  void revealNameError();
}

async function submitName() {
  const p = pending.value;
  if (!p) return;
  if (validateBasename(pendingName.value)) return; // invalid: keep the input
  try {
    const result =
      p.mode === "create"
        ? await explorer.createEntry(p.parentDir, pendingName.value, p.isDir)
        : await explorer.renameEntry(p.relativePath, pendingName.value);
    // Clear pending BEFORE the input unmounts so the blur handler no-ops.
    pending.value = null;
    pendingError.value = null;
    selectedPaths.value = [result.relative_path];
    selectionAnchor.value = result.relative_path;
    focusPath(result.relative_path);
    flash(p.mode === "create" ? "explorer.status.created" : "explorer.status.renamed", {
      name: fileName(result.relative_path),
    });
  } catch (e) {
    // Backend rejection (conflict / invalid / …): keep the input open and
    // show the stable error next to it (03 §4).
    pendingError.value = errorI18nKey(e);
    await focusNameInput(p.mode === "create");
    await revealNameError();
  }
}

function cancelName() {
  const p = pending.value;
  pending.value = null;
  pendingError.value = null;
  // Focus restore (03 §4): back to the row that hosted the input.
  void focusRow(p?.mode === "rename" ? p.relativePath : null);
}

/** Blur commits only when non-empty and locally valid (03 §4). Escape and
 *  successful submits clear `pending` before the blur event lands, so this
 *  only fires for genuine focus loss (clicking elsewhere). */
function onNameBlur() {
  const p = pending.value;
  if (!p) return;
  if (pendingName.value && !validateBasename(pendingName.value)) {
    void submitName();
  } else {
    cancelName();
  }
}

function isRenaming(node: WorkspaceNode): boolean {
  return pending.value?.mode === "rename" && pending.value.relativePath === node.relative_path;
}

/** Create input renders right below the target dir row (first-child slot);
 *  for the root target it renders above the first row (or alone in an empty
 *  tree — handled by the standalone template branch). */
function createInputAfterNode(node: WorkspaceNode): boolean {
  return pending.value?.mode === "create" && node.relative_path === pending.value.parentDir;
}

function focusPath(relativePath: string) {
  focusIndex.value = explorer.visibleNodes.findIndex((n) => n.relative_path === relativePath);
}

async function focusRow(relativePath: string | null) {
  await nextTick();
  if (!relativePath) return;
  const el = document.querySelector<HTMLElement>(
    `[data-path="${CSS.escape(relativePath)}"]`,
  );
  el?.focus();
}

// --- paste ---

async function pasteInto(destinationDir: string) {
  menu.value = null;
  try {
    const result = await explorer.pasteEntry(destinationDir);
    const names = result.results.map((item) => item.relative_path);
    selectedPaths.value = names;
    if (names.length === 1) focusPath(names[0]);
    const complete = showBatchResult(
      "explorer.batch.pasteTitle",
      names,
      result.failures.map((failure) => ({ path: failure.relative_path, code: failure.code, detail: failure.detail })),
    );
    if (complete) flash("explorer.status.pastedEntries", { count: String(names.length) });
  } catch (e) {
    flash(errorI18nKey(e), undefined, "warn");
  }
}

function requestDelete(paths: string[]) {
  if (paths.length === 0) return;
  pendingDelete.value = { paths };
  menu.value = null;
}

async function confirmDelete() {
  const pending = pendingDelete.value;
  pendingDelete.value = null;
  if (!pending) return;
  const settled = await Promise.allSettled(pending.paths.map((path) => explorer.deleteEntry(path)));
  const succeeded: string[] = [];
  const failures: BatchFailureView[] = [];
  settled.forEach((outcome, index) => {
    if (outcome.status === "fulfilled") succeeded.push(pending.paths[index]);
    else {
      const e = outcome.reason;
      failures.push({ path: pending.paths[index], code: errorCodeOf(e) || "WB_ERR_WORKSPACE_IO", detail: e && typeof e === "object" && "message" in e ? String((e as { message?: unknown }).message) : "" });
    }
  });
  selectedPaths.value = selectedPaths.value.filter((path) => !succeeded.includes(path));
  const complete = showBatchResult("explorer.batch.deleteTitle", succeeded, failures);
  if (complete) flash("explorer.status.deletedEntries", { count: String(succeeded.length) });
}

// --- context menu assembly ---

function nodeFromMenuTarget(target: MenuTarget): WorkspaceNode | null {
  if (target.kind === "root") return null;
  const path = target.relativePath;
  return explorer.visibleNodes.find((node) => node.relative_path === path) ?? nodeOf(path);
}

function buildMenuItems(target: MenuTarget): MenuAction[] {
  const actions: MenuAction[] = [];
  const pasteDisabled = !explorer.canPaste();
  const noWorkspace = !runtime.workspace;
  if (target.kind === "root") {
    actions.push(
      { id: "new-file", label: t("explorer.menu.newFile"), disabled: noWorkspace, run: () => void beginCreate(false, "") },
      { id: "new-folder", label: t("explorer.menu.newFolder"), disabled: noWorkspace, run: () => void beginCreate(true, "") },
      {
        id: "paste",
        label: t("explorer.menu.paste"),
        disabled: pasteDisabled,
        reason: pasteDisabled ? t("explorer.paste.disabled") : undefined,
        run: () => void pasteInto(""),
      },
      { id: "refresh", label: t("explorer.menu.refresh"), run: refreshFromMenu },
    );
    return actions;
  }
  if (target.kind === "dir") {
    actions.push(
      {
        id: "toggle",
        label: t("explorer.menu.toggle"),
        run: () => {
          menu.value = null;
          void explorer.toggleDir(target.relativePath);
        },
      },
      { id: "reveal", label: t("explorer.reveal"), run: () => void revealFromMenu(target) },
      { id: "new-file", label: t("explorer.menu.newFile"), run: () => void beginCreate(false, target.relativePath) },
      { id: "new-folder", label: t("explorer.menu.newFolder"), run: () => void beginCreate(true, target.relativePath) },
      {
        id: "paste",
        label: t("explorer.menu.paste"),
        disabled: pasteDisabled,
        reason: pasteDisabled ? t("explorer.paste.disabled") : undefined,
        run: () => void pasteInto(target.relativePath),
      },
      {
        id: "copy-entry",
        label: t("explorer.menu.copyFolder"),
        run: () => {
          menu.value = null;
          void copyEntriesToClipboard(contextSelection(nodeFromMenuTarget(target)!));
        },
      },
      { id: "rename", label: t("explorer.menu.rename"), run: () => void beginRename(target.relativePath) },
      { id: "move", label: t("explorer.menu.move"), run: () => beginMove(target.relativePath) },
      { id: "delete", label: t("explorer.menu.delete"), run: () => requestDelete(contextSelection(nodeFromMenuTarget(target)!).map((node) => node.relative_path)) },
      { id: "refresh", label: t("explorer.menu.refresh"), run: refreshFromMenu },
    );
    return actions;
  }
  // file target
  actions.push(
    { id: "open", label: t("explorer.open"), run: () => void openFromMenu(target) },
    { id: "reveal", label: t("explorer.reveal"), run: () => void revealFromMenu(target) },
    {
      id: "copy-entry",
      label: t("explorer.menu.copyFile"),
      run: () => {
        menu.value = null;
        void copyEntriesToClipboard(contextSelection(nodeFromMenuTarget(target)!));
      },
    },
    {
      id: "copy-path",
      label: t("explorer.copy"),
      run: () => {
        menu.value = null;
        void copyRelativePath(target.relativePath);
      },
    },
    { id: "paste", label: t("explorer.menu.paste"), disabled: pasteDisabled, reason: pasteDisabled ? t("explorer.paste.disabled") : undefined, run: () => void pasteInto(parentOf(target.relativePath)) },
    { id: "delete", label: t("explorer.menu.delete"), run: () => requestDelete(contextSelection(nodeFromMenuTarget(target)!).map((node) => node.relative_path)) },
  );
  if (target.renamable) {
    actions.push({ id: "rename", label: t("explorer.menu.rename"), run: () => void beginRename(target.relativePath) });
    actions.push({ id: "move", label: t("explorer.menu.move"), run: () => beginMove(target.relativePath) });
  }
  return actions;
}

async function openFromMenu(target: MenuTarget) {
  menu.value = null;
  if (target.kind === "dir") {
    await explorer.toggleDir(target.relativePath);
    return;
  }
  if (target.kind === "root") return;
  await explorer.openFile(target.relativePath);
}

async function revealFromMenu(target: MenuTarget) {
  menu.value = null;
  if (target.kind !== "file" && target.kind !== "dir") return;
  if (settings.target?.kind === "remote" && explorer.workspace) {
    // Remote workspace has no local OS file manager for its path; open the
    // shared remote directory browser at the target's parent (preview.5 R9).
    const parent = parentOf(target.relativePath);
    const base = explorer.workspace.replace(/\/+$/, "");
    revealBrowseInitial.value = parent ? `${base}/${parent}` : base;
    revealBrowseOpen.value = true;
    return;
  }
  await explorer.revealFile(target.relativePath);
}

function refreshFromMenu() {
  menu.value = null;
  void explorer.refreshRoot();
}

const refreshLabel = computed(() =>
  t(explorer.activeKind === "providers" ? "ccswitch.refreshList" : "explorer.refresh"));

/** Toolbar refresh dispatches per active panel (2.2.0 b5 / D-4): the
 *  history tab rescans conversations, the Work Records tab reloads its
 *  collections + provider conversations, everything else refreshes the
 *  file tree/artifacts. This is the ONLY refresh control in the sidebar —
 *  each panel's own refresh button was removed so the action always means
 *  "refresh what I am looking at". */
function onToolbarRefresh() {
  if (explorer.activeKind === "conversations") {
    void explorer.loadConversations(true);
    return;
  }
  if (explorer.activeKind === "work-records") {
    void import("../../stores/workRecords").then(({ useWorkRecordsStore }) => {
      const records = useWorkRecordsStore();
      void records.reload();
    });
    void explorer.loadConversations(true);
    return;
  }
  if (explorer.activeKind === "providers") {
    void providersTab.value?.refresh();
    return;
  }
  void explorer.refreshRoot();
}

const menuItems = computed<MenuAction[]>(() => (menu.value ? buildMenuItems(menu.value.target) : []));

/**
 * The app chrome is CSS-zoomed (`ui.font_scale` → `.app { zoom }`). Under a
 * non-1 zoom, `position: fixed`'s containing block becomes the zoomed ancestor,
 * so `clientX/clientY` (1:1 viewport px) must be divided by the live zoom to
 * land at the pointer. Measure it from the `.app` box (rect.width/offsetWidth
 * is the standard way to read CSS zoom in Chromium) rather than re-deriving
 * the settings formula. Falls back to 1 when the app root is not measurable.
 * (10d r4 note: this menu lives INSIDE the zoomed .app — keep dividing. Only
 * menus teleported OUTSIDE .app use raw viewport px; see TabBar/WorkspaceBar.)
 */
function appZoom(): number {
  const app = document.querySelector<HTMLElement>(".app");
  if (!app) return 1;
  const w = app.offsetWidth || 0;
  return w > 0 ? app.getBoundingClientRect().width / w : 1;
}

function openMenuAt(target: MenuTarget, clientX: number, clientY: number) {
  const items = buildMenuItems(target);
  const zoom = appZoom();
  const menuWidth = 200;
  const menuHeight = 12 + items.length * 26;
  menu.value = {
    target,
    x: Math.max(4, Math.min(clientX / zoom, window.innerWidth / zoom - menuWidth)),
    y: Math.max(4, Math.min(clientY / zoom, window.innerHeight / zoom - menuHeight)),
  };
}

function onRowContextMenu(node: WorkspaceNode, event: MouseEvent) {
  if (!isSelected(node.relative_path)) {
    selectedPaths.value = [node.relative_path];
    selectionAnchor.value = node.relative_path;
  }
  openMenuAt(
    node.kind === "dir"
      ? { kind: "dir", relativePath: node.relative_path }
      : { kind: "file", relativePath: node.relative_path, renamable: true },
    event.clientX,
    event.clientY,
  );
}

/** Watcher change type → localized quiet label (raw enum never hits the UI). */
/** S7: watch a fact's badge type — "renamed" only surfaces when the backend
 *  actually observed one (watcher ModifyKind::Name / record action); the
 *  old name rides `detail` when recorded. */
function badgeTypeOf(change: string): "created" | "modified" | "deleted" | "renamed" | null {
  if (change === "created" || change === "modified" || change === "deleted" || change === "renamed") {
    return change;
  }
  return null;
}
/** S7 legend row: always visible — no toggle (2026-08-28 manual test). */


/** Display a host absolute path for a workspace-relative path. */
function hostPath(relativePath: string): string {
  if (!runtime.workspace) return relativePath;
  const base = runtime.workspace.replace(/\\/g, "/").replace(/\/+$/, "");
  return `${base}/${relativePath}`;
}

/** Artifact rows show only the basename; the full host path is the title. */
function fileName(relativePath: string): string {
  const normalized = relativePath.replace(/\\/g, "/");
  const idx = normalized.lastIndexOf("/");
  return idx >= 0 ? normalized.slice(idx + 1) : normalized;
}

/** Select a file from an artifact/unattributed row. D-11 (2.1.13): the
 * click-to-preview is gone entirely - single-click selects, double-click
 * opens with the system app; a git diff opens in the diff pane below
 * (git source only). */
function onArtifactSelect(relativePath: string) {
  selectedPaths.value = [relativePath];
  selectionAnchor.value = relativePath;
  menu.value = null;
}

function focusNode(index: number) {
  const total = explorer.visibleNodes.length;
  if (total === 0) {
    focusIndex.value = -1;
    return;
  }
  focusIndex.value = (index + total) % total;
}

/** APG tree keyboard: Arrow/Home/End move focus; Enter activates (open /
 *  toggle, D11-19); Space selects only; Shift+F10 / Menu open the context
 *  menu on the focused row. */
function onTreeKeydown(e: KeyboardEvent) {
  // The inline name input owns its keystrokes while it exists — typed
  // characters (including Enter/Space/Arrows) must never move tree focus or
  // activate rows (rename-Enter used to re-open the OLD path, 手测 1).
  if ((e.target as HTMLElement | null)?.tagName === "INPUT") return;
  if (e.key === "Escape") {
    menu.value = null;
    return;
  }
  const focusedNode = explorer.visibleNodes[focusIndex.value];
  if ((e.ctrlKey || e.metaKey) && (e.key === "c" || e.key === "C")) {
    e.preventDefault();
    if (focusedNode && isSelected(focusedNode.relative_path)) void copyEntriesToClipboard(selectedRows());
    else if (focusedNode) void copyEntriesToClipboard([focusedNode]);
    return;
  }
  if ((e.ctrlKey || e.metaKey) && (e.key === "v" || e.key === "V")) { e.preventDefault(); void pasteInto(pasteTargetDir()); return; }
  if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A")) { e.preventDefault(); selectedPaths.value = explorer.visibleNodes.map((node) => node.relative_path); return; }
  if ((e.key === "Delete" || e.key === "Backspace") && focusedNode) { e.preventDefault(); requestDelete(contextSelection(focusedNode).map((node) => node.relative_path)); return; }
  if (e.shiftKey && focusedNode && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault();
    const anchorIndex = explorer.visibleNodes.findIndex((node) => node.relative_path === (selectionAnchor.value ?? focusedNode.relative_path));
    const next = e.key === "ArrowDown" ? focusIndex.value + 1 : focusIndex.value - 1;
    focusNode(next);
    const start = Math.max(0, Math.min(anchorIndex, focusIndex.value));
    const end = Math.min(explorer.visibleNodes.length - 1, Math.max(anchorIndex, focusIndex.value));
    selectedPaths.value = explorer.visibleNodes.slice(start, end + 1).map((node) => node.relative_path);
    return;
  }
  const menuKey = (e.key === "F10" && e.shiftKey) || e.key === "ContextMenu";
  if (menuKey) {
    const node = explorer.visibleNodes[focusIndex.value];
    if (node) {
      e.preventDefault();
      selectedPaths.value = [node.relative_path];
      selectionAnchor.value = node.relative_path;
      openMenuAt(
        node.kind === "dir"
          ? { kind: "dir", relativePath: node.relative_path }
          : { kind: "file", relativePath: node.relative_path, renamable: true },
        40,
        60 + focusIndex.value * 24,
      );
    }
    return;
  }
  if (e.key === "ArrowDown") {
    e.preventDefault();
    focusNode((focusIndex.value < 0 ? -1 : focusIndex.value) + 1);
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    focusNode(focusIndex.value < 0 ? -1 : focusIndex.value - 1);
  } else if (e.key === "Home") {
    e.preventDefault();
    focusNode(0);
  } else if (e.key === "End") {
    e.preventDefault();
    focusNode(explorer.visibleNodes.length - 1);
  } else if (e.key === "Enter") {
    const node = explorer.visibleNodes[focusIndex.value];
    if (node) {
      e.preventDefault();
      onOpen(node);
    }
  } else if (e.key === " ") {
    const node = explorer.visibleNodes[focusIndex.value];
    if (node) {
      e.preventDefault();
      selectedPaths.value = [node.relative_path];
      selectionAnchor.value = node.relative_path;
    }
  }
}
</script>

<template>
  <div class="explorer" data-testid="workspace-explorer">
    <div class="explorer-header">
      <!-- P2-3 手测 r2: VS Code view-header shape — the ACTIVE view's title
           on the left (the tab strip is gone; this is the one place the
           current panel names itself), the action icons right-aligned. -->
      <h2 class="explorer-title">{{ t(TITLE_KEY[explorer.activeKind]) }}</h2>
      <!-- Stage 11 (11c): VS Code-density action row. Icon-only so Compact
           widths never squeeze (03 §2). -->
      <div class="explorer-actions">
        <button
          class="ui-icon-button sm"
          type="button"
          :aria-label="refreshLabel"
          :title="refreshLabel"
          :disabled="!runtime.workspace"
          @click="onToolbarRefresh()"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
            <path d="M13 8a5 5 0 1 1-1.6-3.7" />
            <path d="M13 2.5v3h-3" />
          </svg>
        </button>
        <!-- FIX-3: collapse the dock to the rail (» on the rail re-expands;
             double-click on the drag handle does the same). -->
        <button
          class="ui-icon-button sm"
          type="button"
          :aria-label="t('explorer.collapse')"
          :title="t('explorer.collapse')"
          @click="setExplorerCollapsed(true)"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
            <path d="M10.5 3.5 6 8l4.5 4.5" />
            <path d="M13.5 3.5 9 8l4.5 4.5" />
          </svg>
        </button>
      </div>
    </div>

    <div v-if="explorer.stale" class="explorer-stale" role="status">
      {{ t("explorer.stale") }}
    </div>

    <!-- v2.1.7 S5c: shared top search (VSCode-style). Applies to the active
         panel: files tab = flat match list over every loaded directory;
         artifacts tab = filters every group. Hidden on the services tab. -->
    <div v-if="artifactFilter !== 'services' && artifactFilter !== 'work-records' && artifactFilter !== 'providers' && artifactFilter !== 'extensions'" class="explorer-search">
      <input
        v-model="panelSearch"
        type="search"
        data-testid="explorer-search"
        class="explorer-search-input"
        :placeholder="searchPlaceholder"
        :aria-label="searchPlaceholder"
      />
    </div>

    <!-- b5 D-1: Provider UI（原 TabBar 虚拟页签）与扩展管理进 dock。
         两个独立 v-if（自成块，不接下方 work-records 的 else-if 链）。 -->
    <div
      v-if="explorer.activeKind === 'providers' || explorer.activeKind === 'extensions'"
      class="explorer-body"
      :data-testid="explorer.activeKind === 'providers' ? 'providers-view' : 'extensions-view'"
    >
      <CcSwitchUiTab v-if="explorer.activeKind === 'providers'" ref="providersTab" :visible="true" />
      <ExtensionsView v-else />
    </div>
    <!-- 10e: cross-fade between the tree and artifacts panels (out-in). -->
    <Transition name="fade" mode="out-in">
    <!-- Explorer tree -->
    <div
      v-if="artifactFilter === 'explorer'"
      key="tree"
      class="explorer-body"
      role="tree"
      aria-orientation="vertical"
      @keydown="onTreeKeydown"
      @contextmenu.prevent="openMenuAt({ kind: 'root' }, $event.clientX, $event.clientY)"
    >
      <div v-if="!runtime.workspace" class="explorer-empty">
        <p>{{ t("explorer.empty.workspace") }}</p>
        <!-- P2-1 (A2): empty states carry an action (VS Code parity). -->
        <button class="ui-button sm" @click="runtime.backToPicker()">
          {{ t("explorer.empty.workspaceCta") }}
        </button>
      </div>
      <!-- S5c: active query = flat match list over every LOADED directory
           (collapsed-but-loaded folders included). Click selects; dirs
           expand; files open on double-click like normal rows. Checked
           BEFORE the empty-files state — visibleNodes only counts EXPANDED
           dirs, so a loaded-but-collapsed tree must not read as "empty". -->
      <template v-else-if="searchQuery">
        <p v-if="searchMatches.length === 0" class="explorer-empty">
          {{ t("explorer.searchNoMatch") }}
        </p>
        <div
          v-for="m in searchMatches"
          :key="m.relative_path"
          class="explorer-row search-hit"
          :class="{ selected: selectedPaths.includes(m.relative_path) }"
          :data-path="m.relative_path"
          :title="hostPath(m.relative_path)"
          @click="selectedPaths = [m.relative_path]; selectionAnchor = m.relative_path; m.kind === 'dir' && explorer.toggleDir(m.relative_path)"
          @dblclick="m.kind === 'file' && explorer.openFile(m.relative_path)"
          @contextmenu.prevent.stop="openMenuAt({ kind: m.kind, relativePath: m.relative_path, renamable: nodeOf(m.relative_path) !== null }, $event.clientX, $event.clientY)"
        >
          <TypeIcon class="explorer-typeicon" :name="m.name" :dir="m.kind === 'dir'" :expanded="false" />
          <span class="explorer-name">{{ m.name }}</span>
          <span class="search-dir">{{ dirOf(m.relative_path) }}</span>
        </div>
      </template>
      <p
        v-else-if="explorer.visibleNodes.length === 0 && !explorer.isLoading('') && !explorer.errors[''] && pending === null"
        class="explorer-empty"
      >
        {{ t("explorer.empty.files") }}
      </p>
      <template v-else>
        <!-- Root-level create input: above the first row (or alone when the
             tree is empty — the v-for below never runs). -->
        <div
          v-if="pending?.mode === 'create' && pending.parentDir === ''"
          class="explorer-row name-input-row"
          :style="{ paddingLeft: `${createIndentPx}px` }"
        >
          <input
            :ref="setNameInputEl"
            v-model="pendingName"
            type="text"
            data-testid="name-input"
            class="explorer-name-input"
            :placeholder="pending.isDir ? t('explorer.nameInput.folder') : t('explorer.nameInput.file')"
            :aria-label="pending.isDir ? t('explorer.nameInput.folder') : t('explorer.nameInput.file')"
            @input="onNameInput"
            @keydown.enter.stop.prevent="submitName"
            @keydown.esc.stop.prevent="cancelName"
            @blur="onNameBlur"
          />
          <span v-if="pendingError" class="name-error" role="alert">{{ t(pendingError) }}</span>
        </div>

        <template v-for="(node, i) in explorer.visibleNodes" :key="node.relative_path">
          <div
            :class="['explorer-row', { selected: selectedPaths.includes(node.relative_path), dragging: draggingPath === node.relative_path, 'name-input-row': isRenaming(node) }]"
            :data-path="node.relative_path"
            :data-kind="node.kind"
            role="treeitem"
            :aria-selected="selectedPaths.includes(node.relative_path)"
            :aria-expanded="node.kind === 'dir' ? isExpanded(node) : undefined"
            :aria-level="depthOf(node) + 1"
            :tabindex="i === focusIndex ? 0 : -1"
            :style="{ paddingLeft: `${8 + depthOf(node) * 16}px` }"
            :draggable="true"
            @pointerdown="onMovePointerDown(node, $event)"
            @click="!suppressMoveClick && onSelect(node, $event)"
            @dblclick="onOpen(node)"
            @contextmenu.prevent.stop="onRowContextMenu(node, $event)"
            @dragstart="onDragStart(node, $event)"
            @dragover="draggingPath && node.kind === 'dir' && $event.preventDefault()"
            @drop="draggingPath && node.kind === 'dir' && ($event.preventDefault(), moveTo(draggingPath, node.relative_path))"
            @dragend="onDragEnd"
            @focus="focusIndex = i"
          >
            <span class="explorer-twisty" aria-hidden="true">
              {{ node.kind === "dir" ? (isExpanded(node) ? "▾" : "▸") : "" }}
            </span>
            <TypeIcon
              class="explorer-typeicon"
              :name="node.name"
              :dir="node.kind === 'dir'"
              :expanded="isExpanded(node)"
            />
            <!-- Stage 11 (11c): rename swaps the name span for the inline
                 input; the row itself (indent, icon) stays in place. -->
            <template v-if="isRenaming(node)">
              <input
                :ref="setNameInputEl"
                v-model="pendingName"
                type="text"
                data-testid="name-input"
                class="explorer-name-input"
                :placeholder="pending?.isDir ? t('explorer.nameInput.folder') : t('explorer.nameInput.file')"
                :aria-label="t('explorer.menu.rename')"
                @input="onNameInput"
                @keydown.enter.stop.prevent="submitName"
                @keydown.esc.stop.prevent="cancelName"
                @blur="onNameBlur"
              />
              <span v-if="pendingError" class="name-error" role="alert">{{ t(pendingError) }}</span>
            </template>
            <template v-else>
              <span class="explorer-name" :title="hostPath(node.relative_path)">{{ node.name }}</span>
              <!-- 2.1.9 T6: the tree shows ONLY names — the raw manifest-kind
                   pills (source_change/deliverable enums) and per-node change
                   badges were the classification layer the user cut; changes
                   live in the flat Changes panel, period. -->
            </template>
          </div>
          <!-- Create input for a non-root target: first-child slot under the
               (expanded) target dir row. -->
          <div
            v-if="createInputAfterNode(node)"
            class="explorer-row name-input-row"
            :style="{ paddingLeft: `${createIndentPx}px` }"
          >
            <input
              :ref="setNameInputEl"
              v-model="pendingName"
              type="text"
              data-testid="name-input"
              class="explorer-name-input"
              :placeholder="pending?.mode === 'create' && pending.isDir ? t('explorer.nameInput.folder') : t('explorer.nameInput.file')"
              :aria-label="pending?.mode === 'create' && pending.isDir ? t('explorer.nameInput.folder') : t('explorer.nameInput.file')"
              @input="onNameInput"
              @keydown.enter.stop.prevent="submitName"
              @keydown.esc.stop.prevent="cancelName"
              @blur="onNameBlur"
            />
            <span v-if="pendingError" class="name-error" role="alert">{{ t(pendingError) }}</span>
          </div>
        </template>

        <div v-if="explorer.truncatedExpandedDirs.length" class="explorer-more">
          <button
            v-for="dir in explorer.truncatedExpandedDirs"
            :key="dir"
            class="explorer-mini"
            :disabled="explorer.isLoadingMore(dir)"
            @click="explorer.loadMore(dir)"
          >
            {{ explorer.isLoadingMore(dir) ? t("explorer.loading") : (dir ? t("explorer.loadMore", { dir }) : t("explorer.loadMoreRoot")) }}
          </button>
        </div>

        <p v-if="explorer.errors['']" class="explorer-error">{{ explorer.errors[""] }}</p>
      </template>
    </div>


    <!-- v2.1.15 b6: Work Records aggregates provider conversations while
         All Sessions keeps its unchanged flat history semantics. -->
    <WorkRecordsView
      v-else-if="artifactFilter === 'work-records'"
      key="work-records"
      :workspace="explorer.workspace"
    />

    <!-- Artifacts panel -->
    <!-- v2.1.8 T4 手测反馈 #3: agent history panel (own tab). Left click
         resumes; right click offers 打开/删除 (design §1c two-call flow). -->
    <!-- b8 R4: History is no longer a standalone module. The same pane is
         embedded by Work Records > All Sessions. -->
    <ConversationsPane
      v-else-if="artifactFilter === 'conversations'"
      key="conversations"
    />

    <div v-else-if="artifactFilter === 'artifacts'" key="artifacts" class="explorer-body artifacts-panel">
      <!-- v2.1.13 D-6: source indicator - git (authoritative, local repo,
           read-only status/diff) or the watcher session-log fallback. -->
      <p class="changes-source" :class="'src-' + explorer.changesSource">
        {{ changeSourceLabel }}
      </p>
      <p v-if="!changeRows.length" class="explorer-empty">
        {{ searchQuery ? t("explorer.searchNoMatch") : t("explorer.empty.artifacts") }}
      </p>
      <div class="change-tree">
        <div
          v-for="{ node, depth } in changeTreeRows"
          :key="(node.dir ? 'd:' : 'f:') + node.path"
          class="explorer-row change-row"
          :class="{ selected: !node.dir && selectedPaths.includes(node.path) }"
          :style="{ paddingLeft: 6 + depth * 12 + 'px' }"
          @click="onRowClick(node)"
          @dblclick="!node.dir && explorer.openFile(node.path)"
          @contextmenu.prevent.stop="!node.dir && openMenuAt({ kind: 'file', relativePath: node.path, renamable: nodeOf(node.path) !== null }, $event.clientX, $event.clientY)"
        >
          <span v-if="node.dir" class="change-twisty">{{ changeExpanded.has(node.path) ? "▾" : "▸" }}</span>
          <span class="explorer-name" :title="hostPath(node.path)">{{ node.name }}</span>
          <span v-if="node.dir" class="change-count">{{ subtreeCount(node) }}</span>
          <ChangeBadge v-else-if="badgeTypeOf(node.type)" :type="badgeTypeOf(node.type)!" />
        </div>
      </div>
        </div>

    <!-- svc-4+: Web services panel (gateway state + registered services) -->
    <div v-else-if="artifactFilter === 'services'" key="services" class="explorer-body services-panel">
      <HostToolsServicePanel />
      <section class="registered-services">
        <h3>{{ t("sidebar.registeredServices") }}</h3>
        <p v-if="!servicesSupported" class="explorer-empty">{{ t("sidebar.webServicesUnsupported") }}</p>
        <template v-else-if="runtime.webServices">
          <p v-if="runtime.webServices.gateway.state !== 'ready'" class="explorer-empty">
            {{ gatewayReasonText ?? t("sidebar.webReason.runtime_not_running") }}
          </p>
          <p
            v-else-if="registeredServices.length === 0"
            class="explorer-empty"
          >
            {{ t("sidebar.webServicesNone") }}
          </p>
          <template v-else>
            <div class="services-gateway">{{ t("sidebar.webGatewayReady") }} <span class="mono">:{{ runtime.webServices.gateway.host_port }}</span></div>
            <div
              v-for="s in registeredServices"
              :key="s.port"
              class="explorer-row service-row"
              :title="t('sidebar.serviceCopyUrl', { url: s.url })"
            >
              <span class="explorer-name">{{ serviceLabel(s.port, s.name) }}</span>
              <span class="service-port mono">{{ s.port }}</span>
              <span class="service-protocol" :title="t('sidebar.serviceProtocolLabel')">{{ t(`sidebar.serviceProtocol.${s.protocol}`) }}</span>
              <span class="service-state" :title="t('sidebar.serviceStateLabel')">{{ t(`sidebar.serviceState.${s.state}`) }}</span>
              <span class="service-actions">
                <button
                  class="ui-icon-button sm"
                  type="button"
                  :aria-label="t('sidebar.copy')"
                  :title="t('sidebar.copy')"
                  @click="copyServiceUrl(s.port)"
                >
                  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
                    <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
                    <path d="M10.5 3.5h-7a1 1 0 0 0-1 1v7" />
                  </svg>
                </button>
                <button
                  class="ui-icon-button sm"
                  type="button"
                  :aria-label="t('sidebar.serviceOpen')"
                  :title="t('sidebar.serviceOpen')"
                  @click="runtime.openWebService(s.port)"
                >
                  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
                    <path d="M6.5 9.5 13 3" />
                    <path d="M9 3h4v4" />
                    <path d="M13 9.5v3a1.5 1.5 0 0 1-1.5 1.5h-8A1.5 1.5 0 0 1 2 12.5v-8A1.5 1.5 0 0 1 3.5 3h3" />
                  </svg>
                </button>
              </span>
            </div>
          </template>
          <p v-if="runtime.webServicesError" class="explorer-error">{{ runtime.webServicesError.message }}</p>
        </template>
        <p v-else class="explorer-empty">{{ t("explorer.loading") }}</p>
      </section>
    </div>
    </Transition>

    <!-- Context menu (10e: unified pop motion). Stage 11: items are built per
         target kind (root/dir/file) in buildMenuItems. -->
    <Transition name="pop">
    <div
      v-if="menu"
      class="explorer-menu"
      role="menu"
      :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
      @mousedown.stop
      @contextmenu.prevent
    >
      <button
        v-for="item in menuItems"
        :key="item.id"
        role="menuitem"
        :data-action="item.id"
        :disabled="item.disabled"
        :aria-disabled="item.disabled"
        :title="item.disabled ? item.reason : ''"
        @click="item.run()"
      >
        {{ item.label }}
      </button>
    </div>
    </Transition>

    <!-- Click-away backdrop: closes the menu without selecting a tree row. -->
    <div v-if="menu" class="explorer-menu-backdrop" @mousedown="menu = null" @contextmenu.prevent="menu = null" />

    <DirBrowser
      v-if="moveSource"
      :title="t('explorer.menu.move')"
      :initial="''"
      :list="listWorkspaceDir"
      :confirm-label="t('explorer.menu.move')"
      @confirm="onMoveConfirm"
      @close="moveSource = null"
    />
    <DirBrowser
      v-if="revealBrowseOpen"
      :title="t('explorer.reveal')"
      :initial="revealBrowseInitial"
      :list="listRemoteDir"
      :pick="false"
      @close="revealBrowseOpen = false"
    />
    <div v-if="pendingDelete" class="explorer-dialog-backdrop" @mousedown.stop>
      <div class="explorer-dialog" role="dialog" aria-modal="true" :aria-label="t('explorer.batch.deleteTitle')" data-testid="explorer-delete-dialog">
        <p>{{ t("explorer.batch.deleteConfirm", { count: pendingDelete.paths.length }) }}</p>
        <ul class="explorer-dialog-list"><li v-for="path in pendingDelete.paths" :key="path">{{ path }}</li></ul>
        <div class="explorer-dialog-actions">
          <button type="button" data-testid="explorer-delete-cancel" @click="pendingDelete = null">{{ t("explorer.batch.cancel") }}</button>
          <button type="button" class="danger" data-testid="explorer-delete-confirm" @click="confirmDelete">{{ t("explorer.menu.delete") }}</button>
        </div>
      </div>
    </div>
    <div v-if="batchReport" class="explorer-dialog-backdrop" @mousedown.stop>
      <div class="explorer-dialog" role="alertdialog" aria-modal="true" :aria-label="t(batchReport.titleKey)" data-testid="explorer-batch-report">
        <p>{{ t("explorer.batch.summary", { success: batchReport.succeeded.length, failure: batchReport.failures.length }) }}</p>
        <ul class="explorer-dialog-list">
          <li v-for="path in batchReport.succeeded" :key="'ok:' + path">{{ path }} — {{ t("explorer.batch.success") }}</li>
          <li v-for="failure in batchReport.failures" :key="'fail:' + failure.path">{{ failure.path }} — {{ t(errorI18nKey({ code: failure.code })) }}<small v-if="failure.detail">{{ failure.detail }}</small></li>
        </ul>
        <div class="explorer-dialog-actions"><button type="button" data-testid="explorer-batch-close" @click="batchReport = null">{{ t("explorer.batch.close") }}</button></div>
      </div>
    </div>
    <!-- Transient operation feedback (copy/paste/create/rename outcomes). -->
    <Transition name="pop">
      <div
        v-if="status"
        class="explorer-status"
        :class="{ warn: status.tone === 'warn' }"
        role="status"
      >
        {{ t(status.key, status.params ?? {}) }}
      </div>
    </Transition>

  </div>
</template>

<style scoped>
.explorer {
  display: flex;
  flex-direction: column;
  /* 钉满宿主（.explorer-panel 是普通块容器）：没有这条，根节点高度随
   * 内容无限生长，.explorer-body 的 overflow-y 永不触发——「文件太多
   * 看不到下面的内容」（待解决池 #，2026-09-21 用户指派入版）。 */
  height: 100%;
  min-height: 0;
  position: relative;
  font-size: var(--font-md);
}
.explorer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-1) var(--space-2);
  border-bottom: var(--border-w) solid var(--border);
}
/* P2-3 手测 r1#2 (user ruling): the text tabs are GONE — the activity
 * rail owns panel switching; this header is the action row only. */
.explorer-actions {
  display: flex;
  gap: 2px;
}
/* P2-3 手测 r2: the view title — VS Code's small quiet caps (a no-op for
 * CJK) sitting left while the actions ride space-between to the right. */
.explorer-title {
  margin: 0;
  font-size: var(--font-xs);
  font-weight: 600;
  letter-spacing: 0.5px;
  color: var(--text-faint);
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.explorer-body {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.explorer-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 24px;
  padding: 0 var(--space-2);
  margin: 0 var(--space-1);
  border-radius: var(--radius-sm);
  color: var(--text-2);
  cursor: pointer;
  white-space: nowrap;
  transition: background-color var(--duration-normal) var(--ease);
}
.explorer-row:hover {
  background: var(--surface-hover);
}
.explorer-row.selected {
  background: var(--accent-soft);
  color: var(--text);
}
/* Stage 11 (11d): twisty slot (dirs only) + fixed-size type icon slot so
 * every row keeps the same two-slot rhythm without changing row height. */
.explorer-twisty {
  width: 14px;
  flex: none;
  color: var(--text-muted);
}
.explorer-typeicon {
  flex: none;
  color: var(--text-muted);
}
.explorer-row.dragging {
  opacity: 0.5;
}
.explorer-name {
  overflow: hidden;
  text-overflow: ellipsis;
}
/* Stage 11 (11c): inline create/rename input. min-width:0 keeps the input
 * inside the padded row under CSS zoom / Compact widths (01 风险表). */
.explorer-name-input {
  flex: 1;
  min-width: 0;
  height: 20px;
  padding: 0 4px;
  background: var(--surface-3);
  color: var(--text);
  border: var(--border-w) solid var(--accent);
  border-radius: var(--radius-sm);
  font: inherit;
  outline: none;
}
/* Stable error shown next to the input, never closing it (03 §4). Anchored
 * below the row so it never reflows the tree. */
.name-error {
  position: absolute;
  top: 100%;
  left: 0;
  z-index: 2;
  margin-top: 2px;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: var(--border-w) solid var(--border-2);
  box-shadow: var(--shadow-menu);
  color: var(--warn);
  font-size: var(--font-xs);
  white-space: nowrap;
}
.name-input-row {
  position: relative;
  cursor: default;
}
.explorer-child {
  padding-left: 24px;
}
.explorer-badge {
  font-size: var(--font-xs);
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--accent-soft);
}
/* FIX-1: distinct color + glyph per agent (claude: warm ✳ / codex: cool ◈). */
.agent-glyph { font-weight: 700; border: 1px solid transparent; }
.agent-claude { color: var(--warn, #e8862d); background: color-mix(in srgb, var(--warn, #e8862d) 12%, transparent); }
.agent-codex { color: var(--info, #4c9ce8); background: color-mix(in srgb, var(--info, #4c9ce8) 12%, transparent); }
.explorer-label {
  display: inline-flex;
  align-items: center;
  line-height: 1;
  font-size: var(--font-xs);
  color: var(--text-muted);
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* v2.1.8 T4: agent history conversation rows (变更页第 5 组). The whole row
 * is a resume button; the title carries the extracted first-user-message. */
.conversation-row {
  cursor: pointer;
  flex-wrap: wrap;
}
/* 批 8 手测: per-agent section header — only rendered when both agents
 * have history (a lone header is noise, not info). */
.conversation-group-label {
  display: flex;
  align-items: baseline;
  gap: var(--space-1);
  margin: var(--space-2) 2px 2px;
  font-size: var(--font-xs);
  font-weight: 700;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--text-muted);
}
/* 批 2 聊天式 UI: hover chip opening the read-only transcript viewer. */
/* b3: shared pill geometry for the hover chip AND the agent glyph — the
 * two were ~4px apart in height with mismatched radii (user report
 * 2026-09-22: 徽标/按钮参差不齐). The transparent border keeps the glyph
 * box exactly as tall as the bordered chip. */
.conversation-pill {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  height: 20px;
  padding: 0 var(--space-2);
  font-size: var(--font-xs);
  line-height: 1;
  border-radius: var(--radius-pill);
  white-space: nowrap;
}
/* The glyph char gets its own box — fallback-font metrics (Segoe UI Symbol
 * on Windows) otherwise inflate the line box and lift the whole badge. */
.agent-glyph .glyph { line-height: 1; font-size: var(--font-sm); }
.cv-view-chip {
  opacity: 0;
  transition: opacity var(--duration-fast) ease;
  border: 1px solid var(--border, color-mix(in srgb, currentColor 18%, transparent));
  color: var(--text-2);
  cursor: pointer;
}
.conversation-row:hover .cv-view-chip,
.cv-view-chip:focus-visible {
  opacity: 1;
}
.cv-view-chip:hover {
  background: color-mix(in srgb, currentColor 8%, transparent);
}
.conversation-title {
  font-weight: 500;
  /* b7 (T3-2): a long title must SHRINK and ellipsize, not push the
   * count/chip/badge out of alignment (user report: 名过长时错位). */
  flex: 1 1 0;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.conversation-resume-error {
  flex-basis: 100%;
  font-size: var(--font-xs);
  color: var(--warn);
  padding-left: var(--space-2);
}
.conversation-rename {
  flex: 1 1 120px;
  min-width: 0;
}
.conversation-rename input {
  width: 100%;
  font-size: var(--font-sm);
}
.unattributed {
  opacity: 0.75;
}
.explorer-stale,
.explorer-error {
  padding: var(--space-1) var(--space-2);
  color: var(--warn);
  font-size: var(--font-sm);
}
.explorer-empty {
  padding: var(--space-2);
  color: var(--text-muted);
  /* P2-1: empty states stack text + CTA action. */
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
}
.explorer-more {
  padding: var(--space-1) var(--space-2);
}
/* svc-4+: web services panel */
.registered-services { display: grid; gap: var(--space-2); min-width: 0; padding-top: var(--space-3); border-top: var(--border-w) solid var(--border); }
.registered-services h3 { margin: 0; font-size: var(--font-md); color: var(--text); }
.services-gateway {
  padding: var(--space-1) var(--space-2);
  color: var(--text-muted);
  font-size: var(--font-xs);
}
.services-gateway .mono { font-family: var(--font-mono); color: var(--info); }
.service-row .service-port { font-size: 10px; color: var(--text-faint); font-family: var(--font-mono); }
.service-row .service-protocol,
.service-row .service-state { font-size: var(--font-xs); color: var(--text-muted); flex-shrink: 0; }
.service-row .service-actions { margin-left: auto; display: inline-flex; gap: 2px; opacity: 0; transition: opacity var(--duration-normal) var(--ease); }
.service-row:hover .service-actions, .service-row:focus-within .service-actions { opacity: 1; }
.explorer-menu-backdrop {
  position: fixed;
  inset: 0;
  z-index: calc(var(--z-overlay) - 1);
}
.explorer-menu {
  position: fixed;
  z-index: var(--z-overlay);
  background: var(--surface-2);
  border: var(--border-w) solid var(--border-2);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-menu);
  padding: var(--space-1);
  display: flex;
  flex-direction: column;
  min-width: 140px;
}
.explorer-menu button {
  background: none;
  border: none;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  text-align: left;
  min-height: 24px;
  padding: 0 var(--space-2);
  cursor: pointer;
  font-size: var(--font-sm);
  transition: background-color var(--duration-normal) var(--ease),
    color var(--duration-normal) var(--ease);
}
.explorer-menu button:hover:not(:disabled) {
  background: var(--surface-active);
  color: var(--text);
}
.explorer-menu button:disabled {
  color: var(--text-muted);
  cursor: default;
}
.explorer-menu button:focus-visible {
  outline: var(--focus-ring-width) solid var(--focus);
  outline-offset: calc(-1 * var(--focus-ring-offset));
}
/* Stage 11 (11c): transient operation feedback chip (bottom-right). */
.explorer-status {
  position: absolute;
  right: var(--space-2);
  bottom: var(--space-2);
  z-index: var(--z-overlay);
  max-width: calc(100% - var(--space-4));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: var(--border-w) solid var(--border-2);
  box-shadow: var(--shadow-menu);
  color: var(--text-muted);
  font-size: var(--font-xs);
  pointer-events: none;
}
.explorer-status.warn {
  color: var(--warn);
}
.explorer-row.selected { background: var(--surface-active); color: var(--text); }
.explorer-dialog-backdrop { position: fixed; inset: 0; z-index: calc(var(--z-overlay) + 1); background: var(--scrim, rgba(0,0,0,.4)); display: flex; align-items: center; justify-content: center; }
.explorer-dialog { width: min(460px, 90vw); max-height: 80vh; overflow: auto; padding: var(--space-3); background: var(--surface); border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-md); box-shadow: var(--shadow-menu); }
.explorer-dialog-list { margin: var(--space-2) 0; padding-left: 1.2em; color: var(--text-muted); font-size: var(--font-sm); }
.explorer-dialog-actions { display: flex; justify-content: flex-end; gap: var(--space-2); }
.explorer-dialog-actions .danger { color: var(--error-fg); }
.explorer-mini {
  background: none;
  border: none;
  color: inherit;
  cursor: pointer;
  font-size: var(--font-xs);
}
.artifacts-group {
  margin: var(--space-1) var(--space-2) 2px;
  color: var(--text-muted);
  font-size: var(--font-xs);
  text-transform: uppercase;
}
/* --- S5c: shared search box, artifact chips, collapsible group heads --- */
.explorer-search { padding: var(--space-1) var(--space-2); border-bottom: var(--border-w) solid var(--border); }
.explorer-search-input {
  width: 100%; box-sizing: border-box;
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-sm); padding: 0 var(--space-2); font-size: var(--font-sm);
}
.explorer-search-input:focus-visible {
  outline: var(--focus-ring-width) solid var(--focus); outline-offset: var(--focus-ring-offset);
}
.search-hit .search-dir {
  margin-left: auto; color: var(--text-faint); font-size: var(--font-xs);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 45%;
}
.artifact-chips {
  display: flex; flex-wrap: wrap; gap: 4px;
  padding: var(--space-1) var(--space-2);
}
.artifact-chip {
  background: var(--surface-3); color: var(--text-2);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-sm);
  font-size: var(--font-xs); padding: 1px var(--space-2); cursor: pointer;
}
.artifact-chip.active { background: var(--accent-soft); color: var(--text); border-color: var(--border-strong); }
.artifact-chip:hover:not(.active) { background: var(--surface-hover); }
.artifacts-group-head {
  display: flex; align-items: center; gap: 6px; width: 100%;
  margin: var(--space-1) var(--space-2) 2px; padding: 0;
  background: transparent; border: none; cursor: pointer;
  color: var(--text-muted); font-size: var(--font-xs); text-transform: uppercase;
  text-align: left;
}
.artifacts-group-head:hover { color: var(--text-2); }
.artifacts-group-head .twisty { width: 12px; }
.artifacts-group-head .group-count {
  color: var(--text-faint); text-transform: none;
}
/* --- v2.1.13 changes-page: source indicator + projection tree + diff --- */
.changes-source {
  margin: 0 0 6px; padding: 2px 8px; font-size: var(--font-xs);
  color: var(--text-muted); border-left: 2px solid var(--border);
}
.changes-source.src-git { color: var(--text-2); border-left-color: var(--status-ok); }
.change-tree { min-width: 0; }
.change-row { display: flex; align-items: center; gap: 6px; }
.change-twisty { width: 12px; flex: 0 0 12px; color: var(--text-muted); }
.change-count { margin-left: auto; color: var(--text-muted); font-size: var(--font-xs); }
.diff-pane {
  border-top: 1px solid var(--border); margin-top: 6px; padding-top: 6px;
  max-height: 45%; overflow: auto;
}
.diff-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.diff-path { font-family: var(--font-mono); font-size: var(--font-xs); color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.diff-body {
  margin: 4px 0 0; font-family: var(--font-mono); font-size: var(--font-xs);
  white-space: pre; overflow-x: auto; line-height: 1.35;
}
.diff-add { display: block; color: var(--status-ok); }
.diff-del { display: block; color: var(--status-err); }
.diff-hunk { display: block; color: var(--text-muted); }
.diff-ctx { display: block; color: var(--text-2); }

</style>

