import { computed, ref, watch } from "vue";
import { confirm, open } from "@tauri-apps/plugin-dialog";
import { Channel } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  isPermissionGranted,
  requestPermission,
  sendNotification,
} from "@tauri-apps/plugin-notification";
import type {
  BuildEvent,
  BuildProgressData,
  BuildStatus,
  ConversationSummary,
  Freshness,
  HistoryPatch,
  LaunchAgent,
  LaunchConfig,
  Layout,
  PaneRuntime,
  PreflightReport,
  PtyEvent,
  ProviderStatus,
  RuntimeRef,
  RuntimeServicesResult,
  ReconcilePayload,
  RuntimeSnapshot,
  RuntimeState,
  SplitAxis,
  Tab,
  TabExit,
  TabRecord,
  TabSessionState,
  WorkbenchError,
  WorkbenchHistory,
  WorkspaceRecord,
} from "../types";
import * as ipc from "../lib/ipc";
import { useWorkRecordsStore } from "./workRecords";
import { useToastStore } from "./toast";
import { i18n } from "../i18n";
import {
  AGENT_TITLE,
  internalToPersisted,
  newPaneTab,
  normalizePath,
  resolveActiveTabId,
  sameWorkspace,
  tabsFromRecords,
} from "./tabLayout";
import {
  DEFAULT_RATIO,
  MAX_LEAVES as MAX_PANES,
  findLeaf,
  firstLeaf,
  leafCount,
  listLeaves,
  navigateLeaf,
  removeLeaf,
  setRatioBySplitKey,
  singleLeaf,
  splitLeaf,
} from "./paneTree";
import type { NavDir } from "./paneTree";
import { appendWithBudget, type StreamChunk } from "../domain/streamBuffer";
import {
  DEFAULT_TAB_STUCK_THRESHOLDS,
  buildTabStuckReport,
  formatTabStuckLog,
  probePhaseKey,
  type ProbePaneInput,
  type TabStuckReport,
  type TabStuckThresholds,
} from "../features/terminal/stuckProbe";

/** S2.1.a/b startup state machine (02-startup-flow.md §三). S2.2.b adds `conflict`. */
export type WorkbenchStatus =
  | "idle"
  | "negotiating"
  | "blocked"
  | "picker"
  | "preflight"
  | "summary"
  | "starting"
  | "stopping"
  | "building"
  | "cancelled"
  | "conflict"
  | "ready"
  | "error";

const DEFAULT_LAUNCH: LaunchConfig = {
  image: "super-claude:latest",
  network: "direct",
  scope: "project",
};

/** G-08 (Step 5): per-Runtime leaf cap - the 9th concurrent tab is refused
 * (A-G08-8). History saves truncate defensively at the same bound. */
const MAX_TABS = 8;

/** IDEA-1: sentinel id of the virtual Settings tab. Real tab ids are UUIDs,
 * so this never collides. The settings tab is NOT a session tab: it lives
 * outside `tabs` (never persisted, never counted toward MAX_TABS, owns no
 * PTY); `activeTabId` may hold this id while it is open. */
export const SETTINGS_TAB_ID = "settings-tab";

/** Stage 8e (CS-05): the virtual cc-switch Provider UI tab — same contract
 * as the settings tab (no session, never persisted, closes with the tab ×).
 * Coexists with the `cc-switch` TUI tab (advanced diagnostics). */
export const TOPICS_TAB_ID = "topics-tab";

export const CC_SWITCH_UI_TAB_ID = "cc-switch-ui-tab";

export interface LegacyCodexSource { conversation: string; title: string }
export interface LegacyCodexChoice { conversation: string; text: string }
interface ConnectionCheck {
  hot: boolean;
  current: () => boolean;
  confirm: (count: number) => Promise<boolean>;
  verify: (before: boolean, resuming: boolean) => Promise<"previous" | "target">;
}
interface LegacyCodexSwitch {
  provider: string;
  current: () => boolean;
  choose: (sources: LegacyCodexSource[], managedCount: number) => Promise<LegacyCodexChoice | null>;
}

/** IDEA-2 (2d): sentinel id of the workspace-layer「网络与用量」panel —
 * same contract as the Settings sentinel (never persisted, owns no PTY,
 * survives workspace switches/closes; the strip chip and the + ▾ menu are
 * its only entries — no shortcut in v1, WebView2 swallow risk unprobed). */
export const NETWORK_USAGE_TAB_ID = "network-usage-tab";

/** Session states that have reached a terminal outcome (no live PTY). */
export const TERMINAL_STATES: TabSessionState[] = ["exited", "failed", "disconnected"];

/** b3: backend runtimeStates that mean the container is no longer up — every
 * PTY attached to it is gone even if its Exit event never reached the UI. */
const RUNTIME_NOT_RUNNING_STATES: RuntimeState[] = ["stopping", "stopped", "removing", "not_found"];

function uuid(): string {
  return crypto.randomUUID();
}

/** IDEA-3 (3a): shell-owned coordination the instance delegates to. In 3c the
 * workspaces store implements both against the shared history + merged saver;
 * in 3a the runtime facade provides them for exactly one instance. */
export interface WorkspaceRuntimeDeps {
  /** Debounced history-save trigger (the shell owns the save timer + patch). */
  markDirty(): void;
  /** The current shared workbench history (owned by the shell). */
  getHistory(): WorkbenchHistory | null;
  /** Flush pending saves NOW (stopRuntime must persist the layout before it
   * clears tabs - G-07 2026-08-10). */
  flushSave(): Promise<void>;
  /** IDEA-3 (3c): fired once when this instance reaches status "ready"
   * (initTabs settle). The launcher instance materializes into a workspace. */
  onReady?(): void;
  /** runtime-lifecycle-ux (01 §1.3): when reconcile reports the SAME process
   * already materialized this workspace, the shell focuses that instance and
   * returns true (the launcher then resets silently). */
  focusExistingWorkspace?(path: string): boolean;
}

/** IDEA-3 (3a): one workspace's runtime state machine — status, tabs, panes,
 * streams, launch flow. Extracted verbatim from `stores/runtime.ts` (which
 * becomes a facade over instances) so multiple workspaces can coexist in 3c.
 * A plain factory (NOT a pinia store): instances live inside the workspaces
 * store's list; the runtime facade forwards the active one. */
export function createWorkspaceRuntime(deps: WorkspaceRuntimeDeps) {
  /** Stable instance id (never the workspace path — paths change mid-preflight). */
  const id = uuid();
  const status = ref<WorkbenchStatus>("idle");
  const error = ref<WorkbenchError | null>(null);

  const workspace = ref("");
  const runtimeId = ref("");
  const runtimeReady = ref(false);

  // S2.2.b: runtime observation (op-driven; polling lands in S2.3). 03 §四.
  const runtimeState = ref<RuntimeState>("unknown");
  /** Post-launch not_found grace (ms epoch); see applyRuntimeSnapshot. */
  let launchedGuardUntil = 0;
  const runtimeSnapshot = ref<RuntimeSnapshot | null>(null);
  const conflicts = ref<RuntimeSnapshot[]>([]);
  const conflictError = ref<WorkbenchError | null>(null);

  // S2.3.a: freshness + in-flight inspect dedupe (04 §六.1, §五 dedupe).
  const freshness = ref<Freshness>("unknown");
  const inspectInFlight = ref(false);
  /** Only explicit refreshes surface the refresh button's busy label. */
  const userRefreshInFlight = ref(false);

  // S3.1: request_seq / revision anti-revert (04 §六.2). Each observation
  // request gets a monotonic seq; stale (low-seq) responses never overwrite
  // newer state, replacing the S2.2.b observed_at ordering guard.
  const requestSeq = ref(0);
  const lastAppliedSeq = ref(0);
  const revision = ref(0);

  // S2.3.b: per-agent provider cache (claude/codex only; 04 §四.2 "no global
  // provider"). bash/cc-switch are not applicable.
  const providerStatuses = ref<Record<"claude" | "codex", ProviderStatus | null>>({
    claude: null,
    codex: null,
  });
  const providerError = ref<WorkbenchError | null>(null);
  const providerInFlight = ref<"claude" | "codex" | null>(null);

  // svc-4: runtime web services (aisc.runtime-services/v1). Refreshed with
  // the runtime snapshot while running; cleared on stop/reset. The gateway
  // payload carries the canonical URLs — the store never builds them.
  const webServices = ref<RuntimeServicesResult | null>(null);
  const webServicesError = ref<WorkbenchError | null>(null);
  const webServicesInFlight = ref(false);
  let webServicesGeneration = 0;
  const stopServicesContext = watch(
    () => [workspace.value, runtimeId.value] as const,
    ([path, runtime], [oldPath, oldRuntime]) => {
      if (runtime !== oldRuntime || !sameWorkspace(path, oldPath)) clearWebServices();
    },
    { flush: "sync" },
  );

  // S2.4.a: workbench history (02 §九) is SHELL-owned (IDEA-3 3a): the shared
  // doc + revision + recents live in the facade; the instance keeps only its
  // own runtime ref and reads the shared doc through `deps.getHistory()`.
  /** Last runtime started for this workspace; remembered across stops so S2.4.b
   * resume can find it (not cleared on stop). */
  const lastRuntimeRef = ref<RuntimeRef | null>(null);
  const preflight = ref<PreflightReport | null>(null);
  // runtime-lifecycle-ux Stage 3: the reconcile pass that precedes preflight
  // (02 §3). Null while never run / transport-failed; a blocked
  // classification parks here for the (Stage 4) block page.
  const reconcile = ref<ReconcilePayload | null>(null);
  const launch = ref<LaunchConfig>({ ...DEFAULT_LAUNCH });
  const showAdvanced = ref(false);
  const startElapsedMs = ref(0);
  const dockerStarting = ref(false);
  /** When the current Docker wake-up began (ms epoch); drives the summary
   * progress banner's elapsed counter. Null while not starting. */
  const dockerStartedAt = ref<number | null>(null);
  const cancelInspect = ref<RuntimeSnapshot | null>(null);

  // S2.1.b build state (in-memory only, 05 §4.1.5). G-14 (Step 13) adds
  // store-owned timing: startBuild stamps buildStartedAt; the FIRST Promise
  // settle freezes buildFinishedAt/buildDurationMs once (A-G14-1/2/4). The
  // ticking display lives in BuildProgress while building; after settle the
  // frozen duration is shown and never grows.
  const buildStatus = ref<BuildStatus>("idle");
  const buildLog = ref("");
  // v2.1.7 S4 (Gate-S4): structured progress + the full-log path. buildLog
  // is a BOUNDED tail ring — the complete raw output lives in the file the
  // backend names in build.start (A-21748: no unbounded Vue string).
  const buildProgress = ref<BuildProgressData | null>(null);
  const buildLogPath = ref<string | null>(null);
  const BUILD_LOG_RING_CHARS = 64 * 1024;
  const buildTag = ref("");
  const buildError = ref<WorkbenchError | null>(null);
  // S8b: backend-emitted build.warning messages (e.g. the offline unpinned
  // cc-switch fallback) — bounded to the last 5, cleared per build op.
  const buildWarnings = ref<string[]>([]);
  /** G-17: per-pane PTY output buffer (base64 chunks). The store owns the
   * session channel; Terminals replay + stream from here, so remounts never
   * drop output or re-open the session. */
  const paneStreams = ref<Record<string, string[]>>({});
  // S1.3 (F-03): non-reactive pending queue + per-pane byte counters. Chunks
  // land in `pendingChunks` and are flushed once per animation frame through
  // appendWithBudget (bounded, truncation observable) into `paneStreams` as a
  // single array replacement - high-frequency writes never hit the reactive
  // tree per chunk. O2 (D-11): chunks carry RAW offsets; the durable offsets
  // array rides the (non-reactive) paneByteCounts pattern.
  /** b6: in-memory before-open conversation snapshots for newly created
   * provider tabs. A tab is linked only when identity is unambiguous (see
   * resolvePendingConversationAssociations); ambiguity is never guessed. */
  type PendingConversationAssociation = {
    knownConversationIds: Set<string> | null;
    collectionId?: string | null;
  };
  const pendingConversationAssociations = new Map<string, PendingConversationAssociation>();
  const lastCreatedTabId = ref<string | null>(null);

  const pendingChunks: Record<string, StreamChunk[]> = {};
  const paneByteCounts: Record<string, number> = {};
  const paneOffsets: Record<string, number[]> = {};
  // b9 (D-8): tab-stuck observability bookkeeping. Non-reactive like the
  // pending queue above: last PTY activity / render-flush times, the observed
  // state phase (for state age) and the last queue depth (stall baseline).
  const paneLastActivityAt: Record<string, number> = {};
  const paneLastFlushAt: Record<string, number> = {};
  // b13 (D-4 实测): throttle for the PTY-output-driven Work Records push (see
  // the output branch in openSession). Non-reactive, like the b9 maps above.
  const paneLastWorkRecordsNotifyAt: Record<string, number> = {};
  const lastProbeQueueDepth: Record<string, number> = {};
  const probePhaseFor = new Map<string, { key: string; since: number }>();
  const loggedStuckKeys = new Set<string>();
  const paneStreamMeta = ref<
    Record<string, { truncated: boolean; truncatedBytes: number; headOffset: number }>
  >({});
  // Monotonic per-pane count of chunks ever appended to the buffer. The rolling
  // window drops the HEAD, so Terminal cannot advance by array length (it never
  // changes once full); it advances by this cursor instead (S1.3 hand-test fix).
  const streamCursor = ref<Record<string, number>>({});
  let flushFrame: number | null = null;
  function scheduleStreamFlush(): void {
    if (flushFrame !== null) return;
    flushFrame = window.requestAnimationFrame(() => {
      flushFrame = null;
      const ids = Object.keys(pendingChunks);
      for (const id of ids) {
        const incoming = pendingChunks[id];
        if (!incoming || incoming.length === 0) continue;
        pendingChunks[id] = [];
        const meta =
          paneStreamMeta.value[id] ?? { truncated: false, truncatedBytes: 0, headOffset: -1 };
        const state = appendWithBudget(
          {
            chunks: paneStreams.value[id] ?? [],
            offsets: paneOffsets[id] ?? [],
            bytes: paneByteCounts[id] ?? 0,
            truncated: meta.truncated,
            truncatedBytes: meta.truncatedBytes,
          },
          incoming,
        );
        paneStreams.value[id] = state.chunks;
        paneOffsets[id] = state.offsets;
        paneByteCounts[id] = state.bytes;
        streamCursor.value[id] = (streamCursor.value[id] ?? 0) + incoming.length;
        paneStreamMeta.value[id] = {
          truncated: state.truncated,
          truncatedBytes: state.truncatedBytes,
          headOffset: state.offsets[0] ?? -1,
        };
        paneLastFlushAt[id] = Date.now(); // b9: a drained queue cannot be stalled
      }
    });
  }
  const buildStartedAt = ref<number | null>(null);
  const buildFinishedAt = ref<number | null>(null);
  const buildDurationMs = ref<number | null>(null);
  /** Monotonic per-build op id (A-G14-2): a superseded build's late settle is
   * ignored so duration/status/notification are never double-written. */
  let buildOpId = 0;
  /** Session-scoped: at most one permission request per launch (A-G14-3). */
  let notificationPermissionRequested = false;

  // S2.2.a: multi-tab. One tab per agent, sharing the runtime (03 §二.3/§六).
  const tabs = ref<Tab[]>([]);
  const reconnectingSessions = new Set<string>();
  type ProviderAgent = "claude" | "codex";
  const pausedProviders = ref<Partial<Record<ProviderAgent, "unknown" | "unified">>>({});
  const holds = new Map<ProviderAgent, () => void>();
  function releaseProvider(agent: ProviderAgent) {
    holds.get(agent)?.();
    holds.delete(agent);
    delete pausedProviders.value[agent];
  }
  function clearHolds() {
    for (const agent of holds.keys()) releaseProvider(agent);
  }
  watch(runtimeId, clearHolds, { flush: "sync" });
  let routeChange: { agent: "claude" | "codex"; done: Promise<void> } | null = null;
  const activeTabId = ref<string | null>(null);
  /** Stage 8e: the virtual cc-switch Provider UI tab is open. (The Settings
   * tab moved to the WORKSPACE layer in IDEA-3 3d — see stores/workspaces.) */
  const topicsTabOpen = ref(false);
  const topicLaunchContext = ref<{ collectionId?: string; directory: string } | null>(null);
  watch(topicsTabOpen, open => { if (!open) topicLaunchContext.value = null; }, { flush: "sync" });
  const ccSwitchUiTabOpen = ref(false);

  let startTimer: number | null = null;

  async function pickWorkspace() {
    const picked = await open({ directory: true, multiple: false, title: i18n.global.t("runtime.pickWorkspace") });
    if (typeof picked === "string") workspace.value = picked;
  }

  function resetWorkspace() {
    tabs.value = [];
    activeTabId.value = null;
    topicsTabOpen.value = false;
    ccSwitchUiTabOpen.value = false;
    preflight.value = null;
    runtimeId.value = "";
    runtimeState.value = "unknown";
    runtimeSnapshot.value = null;
    conflicts.value = [];
    conflictError.value = null;
    freshness.value = "unknown";
    inspectInFlight.value = false;
    if (dockerRetryTimer !== null) {
      window.clearTimeout(dockerRetryTimer);
      dockerRetryTimer = null;
    }
    dockerStarting.value = false;
    dockerStartedAt.value = null;
    requestSeq.value = 0;
    lastAppliedSeq.value = 0;
    revision.value = 0;
    clearProviderStatuses();
    clearWebServices();
    resetStuckProbeState();
  }

  function backToPicker() {
    resetWorkspace();
    status.value = "picker";
  }

  /** IDEA-3 (3c): final teardown for a CLOSED workspace (closeWorkspace in
   * the workspaces store). Releases the per-pane stream buffers — the only
   * writer that ever did — and stops the instance-scoped timers, so removing
   * a workspace bounds the memory it held (buffers were never GC'd before).
   * The instance itself is dropped from the workspaces list right after. */
  function dispose(): void {
    clearHolds();
    stopServicesContext();
    clearWebServices();
    stopTimer();
    if (dockerRetryTimer !== null) {
      window.clearTimeout(dockerRetryTimer);
      dockerRetryTimer = null;
    }
    if (flushFrame !== null) {
      window.cancelAnimationFrame(flushFrame);
      flushFrame = null;
    }
    paneStreams.value = {};
    paneStreamMeta.value = {};
    streamCursor.value = {};
    for (const k of Object.keys(pendingChunks)) delete pendingChunks[k];
    for (const k of Object.keys(paneByteCounts)) delete paneByteCounts[k];
    resetStuckProbeState();
  }

  // S2.1.b: build the image with `aisc build --events` (05 §4.1).
  // G-14 (Step 13): the terminal outcome is authoritative from the Promise
  // settle only - the Channel never writes terminal state (A-G14-2). The FIRST
  // settle for the current op freezes buildFinishedAt/buildDurationMs once and
  // triggers the background notification (A-G14-1/3).
  async function startBuild(tag: string) {
    const op = ++buildOpId;
    buildTag.value = tag;
    buildLog.value = "";
    buildProgress.value = null;
    buildLogPath.value = null;
    buildError.value = null;
    buildWarnings.value = [];
    buildStatus.value = "building";
    buildStartedAt.value = Date.now();
    buildFinishedAt.value = null;
    buildDurationMs.value = null;
    status.value = "building";
    // Channel streams opaque build.output chunks for the tail log AND the
    // structured build.progress facts (S4: the emitter is the only parser).
    const ch = new Channel<BuildEvent>();
    ch.onmessage = (ev) => {
      if (ev.type === "build.output") {
        const chunk = ev.data?.chunk;
        if (typeof chunk === "string") {
          buildLog.value += chunk;
          if (buildLog.value.length > BUILD_LOG_RING_CHARS) {
            buildLog.value = buildLog.value.slice(-BUILD_LOG_RING_CHARS);
          }
        }
      } else if (ev.type === "build.start") {
        const p = ev.data?.log_path;
        if (typeof p === "string" && p) buildLogPath.value = p;
      } else if (ev.type === "build.progress") {
        buildProgress.value = ev.data as unknown as BuildProgressData;
      } else if (ev.type === "build.warning") {
        // S8b: additive event — backend warns about degraded-but-continuing
        // builds (e.g. offline unpinned cc-switch). Unknown to older CLIs,
        // so absence is normal.
        const m = ev.data?.message;
        if (typeof m === "string" && m) {
          buildWarnings.value = [...buildWarnings.value.slice(-4), m];
        }
      }
    };
    try {
      await ipc.buildImage(tag, ch);
      // Ok return == build.complete (05 §4.1.2). Stay on BuildProgress so the
      // user can review the log; "返回摘要" triggers re-preflight.
      if (op !== buildOpId) return; // superseded build: ignore late settle
      buildStatus.value = "complete";
      void ipc.logUiEvent?.("build", "ok");
    } catch (e) {
      if (op !== buildOpId) return; // superseded build: ignore late settle
      const err = e as WorkbenchError;
      buildError.value = err;
      buildStatus.value = err.code === "WB_ERR_CLI_CANCELLED" ? "cancelled" : "failed";
      void ipc.logUiEvent?.("build", "error", err.code ?? undefined);
    }
    freezeBuildDuration();
    if (buildStatus.value === "complete" || buildStatus.value === "failed") {
      await maybeNotifyBuildFinished();
    }
  }

  /** S4: open the complete build log in the OS file manager (the store keeps
   *  only the bounded tail; the file is the full story). */
  async function revealBuildLog(): Promise<void> {
    const p = buildLogPath.value;
    if (!p) return;
    try {
      await ipc.workspaceRevealDataFile(p);
    } catch {
      /* best-effort UI affordance */
    }
  }

  /** Freeze the final duration on the first settle of the current op. */
  function freezeBuildDuration(): void {
    const started = buildStartedAt.value;
    if (started === null) return;
    const finished = Date.now();
    buildFinishedAt.value = finished;
    buildDurationMs.value = finished - started;
  }

  /** Background system notification, once per build, complete/failed only
   * (A-G14-1: foreground -> 0 notifications; A-G14-3: permission denied /
   * unavailable never changes the build facts - degrade silently, request
   * permission at most once per launch). */
  async function maybeNotifyBuildFinished(): Promise<void> {
    let background: boolean;
    try {
      const win = getCurrentWindow();
      const [focused, minimized] = await Promise.all([win.isFocused(), win.isMinimized()]);
      background = !focused || minimized;
    } catch {
      return; // cannot determine focus -> no notification (degrade)
    }
    if (!background) return;

    let granted = false;
    try {
      granted = await isPermissionGranted();
      if (!granted && !notificationPermissionRequested) {
        notificationPermissionRequested = true;
        granted = (await requestPermission()) === "granted";
      }
    } catch {
      granted = false;
    }
    if (!granted) return; // denied/default/error: no loop, no re-request

    const duration = ((buildDurationMs.value ?? 0) / 1000).toFixed(1);
    const t = i18n.global.t.bind(i18n.global);
    const body =
      buildStatus.value === "complete"
        ? t("notification.buildComplete", { duration })
        : t("notification.buildFailed");
    try {
      await sendNotification({ title: t("notification.title"), body });
    } catch {
      /* degrade: notification failure never affects build state (A-G14-3) */
    }
  }

  async function cancelBuild() {
    try {
      const hit = await ipc.cancelBuild(buildTag.value);
      if (!hit) {
        // 2026-08-27 manual test (cancel no-op): make a MISSING op visible —
        // previously both transport errors and key misses vanished here.
        void ipc.logUiEvent?.("build", "error", "WB_ERR_BUILD_CANCEL_MISSED");
        console.warn("[build] cancel missed: no active op for", buildTag.value);
      }
    } catch (e) {
      void ipc.logUiEvent?.("build", "error", "WB_ERR_BUILD_CANCEL_FAILED");
      console.error("[build] cancel transport failed:", e);
    }
  }

  function backToSummaryFromBuild() {
    buildStatus.value = "idle";
    buildLog.value = "";
    buildError.value = null;
    // The image was just (re)built; drop the stale preflight and re-run so the
    // image check picks up the new image (otherwise the old "missing" result
    // is shown and Start stays disabled).
    preflight.value = null;
    status.value = "preflight";
    void runPreflight();
  }

  /** Rebuild refresh is read-only: do not reconcile/recycle any container. */
  async function refreshImagePreflight() {
    const currentWorkspace = workspace.value.trim();
    const { image: currentImage, network, scope } = launch.value;
    if (!currentWorkspace) return;
    const report = await ipc.runtimePreflight(currentWorkspace, runtimeId.value,
      currentImage, network, scope);
    if (workspace.value.trim() === currentWorkspace && launch.value.image === currentImage
      && launch.value.network === network && launch.value.scope === scope) {
      preflight.value = report;
    }
  }

  async function runPreflight() {
    if (!workspace.value.trim()) return;
    scheduleSave(); // record workspace selection (path/last_used/last_agent)
    // runtime-lifecycle-ux Stage 3 (01 §1.1, 02 §3/§5): reconcile FIRST —
    // stale Workbench runtimes auto-recycle; the conflict page stops being
    // the normal launch path. Propose a fresh ID. Only the private host
    // preflight may identify an existing, independently verified project.
    // Reuse and restart below consume its matching_runtime_id, never history.
    runtimeId.value = uuid();
    preflight.value = null;
    reconcile.value = null;
    status.value = "preflight";
    error.value = null;
    // Reconcile may delete a previous runtime. Until a private grant can
    // be validated, a host selection is a read-only preflight only.
    if (launch.value.network === "host_proxy") return runPreflightChecks();
    try {
      const payload = await ipc.runtimeReconcile(workspace.value.trim());
      reconcile.value = payload;
      if (!payload.can_proceed) {
        if (payload.classification === "docker_unavailable") {
          // S8a (VM retest feedback #1): "cannot verify — docker is down" is
          // NOT a workspace conflict. Falling through lets preflight own the
          // gate: the summary page shows the failing docker check with the
          // actionable 启动 Docker button + auto wake-up (and, since S8h, the
          // structured not-installed error). The old route parked on the
          // generic 「启动已被阻断」 block page with the reason behind 诊断.
          void ipc.logUiEvent?.("reconcile_docker_unavailable", "error", payload.error_code ?? undefined);
        } else {
          if (payload.classification === "active_same_instance") {
            if (deps.focusExistingWorkspace?.(workspace.value.trim())) {
              // Same process already materialized this workspace: it got focused
              // — this launcher resets silently (01 §1.3).
              resetWorkspace();
              status.value = "picker";
              return;
            }
            // b6 手测 #3（兜底）：同一实例自持租约但无可聚焦工作区 = 刚关闭
            // 工作区的 release 尚未落地。主动 release 后重跑一次 reconcile，
            // 而不是把用户丢进阻断页。
            await ipc.leaseRelease(workspace.value.trim()).catch(() => null);
            const retry = await ipc.runtimeReconcile(workspace.value.trim());
            reconcile.value = retry;
            if (!retry.can_proceed && retry.classification !== "docker_unavailable") {
              status.value = "conflict";
              void loadConflicts();
              void ipc.logUiEvent?.("reconcile_block", "error", retry.error_code ?? undefined);
              return;
            }
          } else {
            // active_other_instance / unknown_owner: the (Stage 4) block page;
            // the conflict status renders it until then.
            status.value = "conflict";
            void loadConflicts();
            void ipc.logUiEvent?.("reconcile_block", "error", payload.error_code ?? undefined);
            return;
          }
        }
      }
    } catch {
      // Reconcile transport failure: fall through to preflight — its docker
      // gate surfaces the real problem (the reconcile CLI shares it).
      reconcile.value = null;
    }
    return runPreflightChecks();
  }

  async function runPreflightChecks() {
    const id = runtimeId.value;
    try {
      const report = await ipc.runtimePreflight(
        workspace.value.trim(),
        id,
        launch.value.image,
        launch.value.network,
        launch.value.scope
      );
      if (id !== runtimeId.value) return;
      preflight.value = report;
      // Route to conflict resolution only when the runtime_conflict check
      // itself failed. `recommended_action=resolve_conflict` is returned for
      // ANY failed check (workspace/image/docker too), so routing on it alone
      // deadlocks when the failure isn't a runtime conflict (no runtimes to
      // list). Other failures go to the summary, which shows the real gate.
      const runtimeConflictFailed = report.checks.some(
        (c) => c.id === "runtime_conflict" && c.status === "fail"
      );
      if (runtimeConflictFailed) {
        status.value = "conflict";
        void loadConflicts();
      } else {
        status.value = "summary";
        // S4.1.b (TODO 20260806 line 76): the installer finish page starts
        // Docker Desktop then immediately opens Workbench, but the engine
        // takes ~30-60s to boot. Auto-retry the docker gate on entry so the
        // finish-page chain resolves without user interaction; the manual
        // 「启动 Docker」 button stays as a fallback. startDockerAndRepreflight
        // is reentrancy-guarded (dockerStarting) so the polling loop's own
        // runPreflight calls never re-trigger it.
        const dockerFailed = report.checks.some(
          (c) => c.id === "docker" && c.status === "fail"
        );
        if (dockerFailed && !dockerStarting.value) {
          void startDockerAndRepreflight();
        }
      }
    } catch (e) {
      if (id !== runtimeId.value) return;
      if (launch.value.network === "host_proxy") {
        preflight.value = null;
        showAdvanced.value = true;
        status.value = "summary";
      } else {
        status.value = "error";
      }
      error.value = e as WorkbenchError;
    }
  }

  function recomputePreflightNeeded() {
    // After changing launch config (image/network/scope), the old preflight is stale.
    preflight.value = null;
    status.value = "preflight";
    void runPreflight();
  }

  /** Start the Docker engine (Docker Desktop) and re-run preflight once the
   * daemon is reachable. Used from the summary when the docker gate is red
   * (auto on entry, or via the 「启动 Docker」 button). Reentrant-call guarded
   * by `dockerStarting`.
   *
   * KI-1 UX (user feedback 2026-08-17): the boot loop probes QUIETLY —
   * `preflight` updates in place on the summary page; the global `status` is
   * never flipped (summary→preflight→summary every 3s was a full-view flash),
   * so the page reads as one continuous progress instead of flicker-then-
   * silence-then-suddenly-ready. */
  let dockerRetryTimer: number | null = null;
  async function startDockerAndRepreflight() {
    if (dockerStarting.value) return; // one polling loop at a time
    error.value = null;
    dockerStarting.value = true;
    dockerStartedAt.value = Date.now();
    const stop = () => {
      dockerStarting.value = false;
      dockerStartedAt.value = null;
      if (dockerRetryTimer !== null) {
        window.clearTimeout(dockerRetryTimer);
        dockerRetryTimer = null;
      }
    };
    try {
      await ipc.startDocker();
      // Docker Desktop takes a while to boot the engine (first run: license
      // dialog + WSL init, ~30-60s); probe every 3s for up to ~2 min
      // instead of one-shot.
      const deadline = Date.now() + 120_000;
      const attempt = async (): Promise<void> => {
        if (await probeDockerPreflight()) {
          stop();
          return;
        }
        if (Date.now() < deadline) {
          dockerRetryTimer = window.setTimeout(attempt, 3_000);
        } else {
          stop();
          error.value = {
            code: "WB_ERR_DOCKER_START_TIMEOUT",
            message: i18n.global.t("runtime.dockerTimeout"),
            technical_detail: null,
            retryable: true,
            action: "start_docker",
          };
        }
      };
      await attempt();
    } catch (e) {
      stop();
      error.value = e as WorkbenchError;
    }
  }

  /** One docker-boot probe: run the preflight CLI WITHOUT the status churn of
   * `runPreflight` (no summary→preflight→summary view swap, no scheduleSave).
   * Returns whether the docker check passes; routes a discovered runtime
   * conflict to the conflict manager exactly like runPreflight. */
  async function probeDockerPreflight(): Promise<boolean> {
    if (!runtimeId.value || !workspace.value.trim()) return false;
    try {
      const report = await ipc.runtimePreflight(
        workspace.value.trim(),
        runtimeId.value,
        launch.value.image,
        launch.value.network,
        launch.value.scope
      );
      preflight.value = report;
      const dockerOk = report.checks.some(
        (c) => c.id === "docker" && c.status === "pass"
      );
      if (dockerOk) {
        const runtimeConflictFailed = report.checks.some(
          (c) => c.id === "runtime_conflict" && c.status === "fail"
        );
        if (runtimeConflictFailed) {
          status.value = "conflict";
          void loadConflicts();
        }
        return true;
      }
      return false;
    } catch {
      return false; // engine still starting - the loop retries
    }
  }

  function startTimerTick() {
    startElapsedMs.value = 0;
    if (startTimer !== null) window.clearInterval(startTimer);
    const begun = Date.now();
    startTimer = window.setInterval(() => {
      startElapsedMs.value = Date.now() - begun;
    }, 200);
  }

  function stopTimer() {
    if (startTimer !== null) {
      window.clearInterval(startTimer);
      startTimer = null;
    }
  }

  // --- S2.2.b: runtime observation + conflict resolution (03 §四/§十) ---

  /** Apply a fresh runtime observation with a simple stale guard (04 §六.2):
   * an older observation must not overwrite a newer one. ISO-UTC strings
   * compare lexicographically = chronologically. */
  /** Apply an observation with its request seq (04 §六.2). A response whose
   * seq is lower than the last applied one is stale (slow poll or superseded
   * control op) and is dropped - it must never overwrite newer state. */
  /** S5/#28: semantic snapshot equality. `observed_at` changes on every poll
   *  by construction — everything ELSE must match for "nothing happened". */
  function snapshotSemanticallyEqual(a: RuntimeSnapshot, b: RuntimeSnapshot): boolean {
    const { observed_at: _ao, ...ra } = a;
    const { observed_at: _bo, ...rb } = b;
    return JSON.stringify(ra) === JSON.stringify(rb);
  }

  function applyRuntimeSnapshot(snap: RuntimeSnapshot, seq: number) {
    if (seq < lastAppliedSeq.value) return; // stale response
    // Manual-test fix (2026-09-07): during the first seconds after a launch,
    // an observation claiming not_found is a misread (engine label-index
    // race on the just-created container, engine_restart side effects) —
    // honoring it flips runtimeState off "running" and gates the provider
    // probe off the claude page for a full poll cycle. A runtime younger
    // than the grace window keeps its launched state; a not_found that
    // PERSISTS past the window (or any full refresh's verdict) settles it.
    if (snap.state === "not_found" && launchedGuardUntil > Date.now()) {
      lastAppliedSeq.value = seq;
      return;
    }
    // v2.1.7 S5/#28: an observation with IDENTICAL content must not re-enter
    // reactivity. The 5s poll assigned a fresh object identity every tick,
    // invalidating every consumer that touches the snapshot — on low-GPU
    // (nested-VM) renderers that read as whole-window flicker. serde structs
    // serialize deterministically, so the (observed_at-stripped) JSON compare
    // is a reliable value gate; identity + revision only change when
    // something actually did.
    // b3: the backend observation is independent of the PTY Exit stream —
    // reconcile the tab running indicator on every accepted observation, so a
    // tab cannot keep displaying `running` after the runtime went down.
    reconcileRunningIndicator(snap.state);
    const prev = runtimeSnapshot.value;
    if (prev !== null && snapshotSemanticallyEqual(prev, snap)) {
      freshness.value = "fresh";
      lastAppliedSeq.value = seq;
      return;
    }
    runtimeSnapshot.value = snap;
    runtimeState.value = snap.state;
    freshness.value = "fresh";
    // Canonical workspace write-back (05 §4.1 / A-INFRA-3): the CLI returns the
    // canonicalized config.workspace; store/history key on that value, never
    // on the raw frontend string.
    if (snap.config?.workspace) {
      workspace.value = snap.config.workspace;
      scheduleSave();
    }
    lastAppliedSeq.value = seq;
    revision.value += 1;
  }

  /** Mark the current observation stale (failed request or app resume). Keeps
   * the last snapshot; P0 shows "Last known · stale" (04 §六.1). */
  function markStale() {
    if (runtimeSnapshot.value) freshness.value = "stale";
  }

  /** Inspect the active runtime now and apply (deduped). Drives the polling
   * loop and the manual Refresh button. Assigns a request seq so a stale
   * response can never overwrite newer state (04 §六.2). */
  /** G-05 (Step 8): only user-initiated refreshes surface the 刷新中 label -
   * background poll cycles must not flip the button every 5s (user report
   * 2026-08-10). */
  async function refreshRuntime(userInitiated = false) {
    if (!runtimeId.value || !workspace.value.trim()) return;
    if (inspectInFlight.value) return;
    if (userInitiated) userRefreshInFlight.value = true;
    inspectInFlight.value = true;
    const seq = ++requestSeq.value;
    const generation = webServicesGeneration;
    try {
      // PERF P1: one invocation carries both halves — the 5s poll tick used
      // to pay the ~750ms sidecar spawn twice (inspect + a fire-and-forget
      // services refresh). One observation = one seq = one observed_at; a
      // null services (server-side 3s deadline) keeps the last good payload.
      const merged = await ipc.runtimeStatus(workspace.value.trim(), runtimeId.value);
      if (generation !== webServicesGeneration) return;
      applyRuntimeSnapshot(merged.snapshot, seq);
      if (generation === webServicesGeneration && merged.services) applyWebServices(merged.services);
    } catch {
      if (generation === webServicesGeneration) markStale();
    } finally {
      if (generation === webServicesGeneration) {
        inspectInFlight.value = false;
        if (userInitiated) userRefreshInFlight.value = false;
      }
    }
  }

  /** PERF P6a: the steady-state poll — zero-spawn raw-engine observation.
   * The light snapshot omits gateway/toolchain fields; merge the previous
   * full observation's values so a light tick never BLANKS them (the
   * periodic full refresh re-settles). Transport failure falls back to the
   * P1 CLI path. Returns true when the light path served the tick. */
  async function refreshRuntimeLight(): Promise<boolean> {
    // The engine's short ID cannot prove an existing channel still belongs
    // to this workspace. Use the same full verification as initial readback.
    if (launch.value.network === "host_proxy") {
      await refreshRuntime();
      return false;
    }
    if (!runtimeId.value || !workspace.value.trim()) return false;
    if (inspectInFlight.value) return false;
    inspectInFlight.value = true;
    const seq = ++requestSeq.value;
    const generation = webServicesGeneration;
    const requestWorkspace = workspace.value.trim();
    const requestRuntime = runtimeId.value;
    try {
      const snap = await ipc.runtimePollLight(requestWorkspace, requestRuntime);
      if (generation !== webServicesGeneration) return false;
      const prev = runtimeSnapshot.value;
      const merged: RuntimeSnapshot = { ...snap };
      if (merged.web_access === undefined && prev?.web_access !== undefined) {
        merged.web_access = prev.web_access;
      }
      if (merged.dependency_policy === undefined && prev?.dependency_policy !== undefined) {
        merged.dependency_policy = prev.dependency_policy;
      }
      if (merged.toolchain === undefined && prev?.toolchain !== undefined) {
        merged.toolchain = prev.toolchain;
      }
      applyRuntimeSnapshot(merged, seq);
      return true;
    } catch {
      if (generation !== webServicesGeneration) return false;
      // Light path unavailable (transport trouble): fall through to the full
      // CLI observation below (worst case = today's behavior).
      try {
        const merged = await ipc.runtimeStatus(requestWorkspace, requestRuntime);
        if (generation !== webServicesGeneration) return false;
        applyRuntimeSnapshot(merged.snapshot, seq);
        if (generation === webServicesGeneration && merged.services) applyWebServices(merged.services);
      } catch {
        if (generation === webServicesGeneration) markStale();
      }
      return false;
    } finally {
      if (generation === webServicesGeneration) inspectInFlight.value = false;
    }
  }

  // --- S2.3.b: provider status (per-agent, claude/codex only; 04 §四.2/§五) ---

  /** Query + cache the provider status for one agent. Only when the runtime is
   * running (04 §五). Per-agent cache, never cross-applied. */
  type ProbeOutcome = "ok" | "unsettled" | "error";
  const providerProbes = new Map<string, Promise<ProbeOutcome>>();
  async function loadProviderStatus(agent: "claude" | "codex", join = false) {
    if (runtimeState.value !== "running") {
      void ipc.logUiEvent?.(`provider_probe ${agent} skip:state=${runtimeState.value}`, "error").catch(() => undefined);
      return "skipped" as const;
    }
    if (!runtimeId.value || !workspace.value.trim()) {
      void ipc.logUiEvent?.(`provider_probe ${agent} skip:noid`, "error").catch(() => undefined);
      return "skipped" as const;
    }
    const key = JSON.stringify([workspace.value.trim(), runtimeId.value, agent]);
    const existing = providerProbes.get(key);
    if (existing) {
      if (join) return existing;
      void ipc.logUiEvent?.(`provider_probe ${agent} skip:inflight`, "error").catch(() => undefined);
      return "skipped" as const;
    }
    const promise = probeProvider(agent, workspace.value.trim(), runtimeId.value);
    providerProbes.set(key, promise);
    try { return await promise; }
    finally { providerProbes.delete(key); }
  }

  async function probeProvider(agent: "claude" | "codex", path: string, rid: string): Promise<ProbeOutcome> {
    const t0 = performance.now();
    providerInFlight.value = agent;
    providerError.value = null;
    let outcome: "ok" | "unsettled" | "error" = "error";
    try {
      const status = await ipc.getProviderStatus(path, rid, agent);
      if (workspace.value.trim() !== path || runtimeId.value !== rid) return "error";
      providerStatuses.value = { ...providerStatuses.value, [agent]: status };
      // PERF P7 fix v2 (manual-test 2026-09-06): a probe that ANSWERS but
      // reports not-yet-configured/unknown is a "world not settled" signal
      // too — cold-boot cc-switch can briefly report not_configured while
      // its daemon finishes rewriting config. The poller must retry at the
      // BASE cadence for those, exactly like transport failures.
      outcome = status.auth_status === "configured" ? "ok" : "unsettled";
    } catch (e) {
      providerError.value = e as WorkbenchError;
    } finally {
      if (providerInFlight.value === agent) providerInFlight.value = null;
      // Manual-test diagnosability (2026-09-06): the provider probe is the
      // claude-page gate and its live timing was invisible in aisc.log
      // (cli_exit only logs at process exit — hung probes vanish). One line
      // per PROBE with outcome + duration lands on the shared timeline.
      void ipc.logUiEvent?.(
        `provider_probe ${agent} ${outcome}`,
        outcome === "ok" ? "ok" : "error",
        `${Math.round(performance.now() - t0)}ms`,
      ).catch(() => undefined);
    }
    return outcome;
  }

  function clearProviderStatuses() {
    providerStatuses.value = { claude: null, codex: null };
    providerError.value = null;
    providerInFlight.value = null;
  }

  // --- svc-4: runtime web services (aisc.runtime-services/v1) ---

  /** Fetch gateway + service list. A stopped/removed runtime is a valid
   * (non-error) observation: the payload reports the unavailable gateway
   * and an empty list, which is exactly what the panel should show. */
  async function refreshWebServices() {
    if (!runtimeId.value || !workspace.value.trim()) return;
    if (webServicesInFlight.value) return;
    webServicesInFlight.value = true;
    const generation = webServicesGeneration;
    try {
      const result = await ipc.runtimeServices(workspace.value.trim(), runtimeId.value);
      if (generation === webServicesGeneration) applyWebServices(result);
    } catch (e) {
      // Old CLI (no runtime services capability) or transport failure — keep
      // the last good payload; the panel gates on the capability anyway.
      if (generation === webServicesGeneration) webServicesError.value = e as WorkbenchError;
    } finally {
      if (generation === webServicesGeneration) webServicesInFlight.value = false;
    }
  }

  /** Shared application path (P1): the merged status call and the standalone
   * services call land here. S5/#28 value-gate — observed_at stripped, so an
   * unchanged payload keeps its object identity (no re-render churn). */
  function applyWebServices(result: RuntimeServicesResult) {
    const stripTs = (r: RuntimeServicesResult) => {
      const { observed_at: _t, ...rest } = r;
      return JSON.stringify(rest);
    };
    if (
      webServices.value === null ||
      stripTs(webServices.value) !== stripTs(result)
    ) {
      webServices.value = result;
    }
    webServicesError.value = null;
  }

  /** Open one registered service's canonical URL. Ids only — the backend
   * re-resolves, validates and hands the URL to the OS opener. */
  async function openWebService(port: number): Promise<void> {
    if (!runtimeId.value || !workspace.value.trim()) return;
    const generation = webServicesGeneration;
    try {
      await ipc.openRuntimeServiceUrl(workspace.value.trim(), runtimeId.value, port);
      if (generation === webServicesGeneration) await refreshWebServices();
    } catch (e) {
      if (generation === webServicesGeneration) webServicesError.value = e as WorkbenchError;
    }
  }

  /** Resolve a service's openable URL (tunnel-local for remote) WITHOUT opening
   * the browser — the Services panel's copy action. Null on resolution error. */
  async function resolveWebServiceUrl(port: number): Promise<string | null> {
    if (!runtimeId.value || !workspace.value.trim()) return null;
    const generation = webServicesGeneration;
    try {
      return await ipc.runtimeServiceUrl(workspace.value.trim(), runtimeId.value, port);
    } catch (e) {
      if (generation === webServicesGeneration) webServicesError.value = e as WorkbenchError;
      return null;
    }
  }

  function clearWebServices() {
    webServicesGeneration += 1;
    // Invalidation releases the old poll; its generation-guarded finally
    // cannot release a newer request that starts after this point.
    inspectInFlight.value = false;
    userRefreshInFlight.value = false;
    webServices.value = null;
    webServicesError.value = null;
    webServicesInFlight.value = false;
  }

  // --- S2.4.a: history persistence (02 §九) ---
  // IDEA-3 (3a): the load/debounce/save cycle is shell-owned; the instance
  // only builds its own patch record and reports dirtiness through deps.

  /** Build a patch for the active workspace (runtime ref + open-tab layout).
   * Only non-idle (open) tabs are recorded so the layout reflects what was
   * actually open and S2.4.b resume can restore those agents. Other workspaces
   * on disk are preserved by the backend merge (02 §九). */
  function buildPatch(hist: WorkbenchHistory | null): HistoryPatch {
    const openTabs = tabs.value.filter((t) => t.sessionState !== "idle");
    // A-G08-3: saved layout records are truncated at the per-Runtime leaf cap
    // (defensive - createTab already refuses the 9th) with a warning.
    const overCap = openTabs.length - MAX_TABS;
    if (overCap > 0) console.warn(`[g08] ${overCap} tab(s) beyond the ${MAX_TABS} cap truncated from history`);
    const savedTabs = openTabs.slice(0, MAX_TABS);
    const tabsRecord = savedTabs.map((t, i) => ({
      tab_id: t.tabId,
      agent: t.agent,
      title: t.title,
      position: i,
      // G-17: persist the split tree; `agent` stays as the flat fallback
      // (03 §6.3 - the v2 writer keeps it in sync via syncProjection).
      ...(t.tree
        ? {
            split_layout: {
              version: 1,
              active_pane_id: t.activePaneId,
              root: internalToPersisted(t.tree),
            },
          }
        : {}),
    }));
    const activeAgent =
      tabs.value.find((t) => t.tabId === activeTabId.value)?.agent ?? tabs.value[0]?.agent ?? "bash";
    const activeTabIdRec = openTabs.some((t) => t.tabId === activeTabId.value)
      ? activeTabId.value
      : null;
    const pathKey = normalizePath(workspace.value);
    // G-07 refinement: stop/start resets empty `tabs` (as does a fresh app
    // start), but the last open layout must survive so 恢复布局 can re-open
    // those sessions. Individual tab closes never empty the array - the only
    // writers are the resets - so an empty array here means "nothing open
    // because of a reset", and the previous layout is preserved.
    const layout: Layout | null =
      tabsRecord.length > 0
        ? { active_tab_id: activeTabIdRec, tabs: tabsRecord }
        : (hist?.workspaces.find((w) => sameWorkspace(w.path, pathKey))?.layout ?? null);
    const rec: WorkspaceRecord = {
      path: pathKey,
      last_used_at: new Date().toISOString(),
      pinned: false,
      last_agent: activeAgent,
      runtime: lastRuntimeRef.value,
      layout,
    };
    return { workspaces: [rec] };
  }

  /** Debounce saves so rapid tab/layout changes coalesce. IDEA-3 (3a): the
   * instance no longer owns the save cycle - dirtiness goes to the shell,
   * which guards on the workspace path and debounces the merged patch. */
  function scheduleSave() {
    deps.markDirty();
  }

  /** Select a recent workspace from history: restore its last launch config
   * (image/network/scope/agent) + runtime ref (02 §六 priority: the workspace's
   * last confirmed config beats the built-in default), then preflight. This
   * makes preflight match the existing runtime (reuse/restart) instead of
   * spurious-conflicting with the default image. */
  function selectRecentWorkspace(path: string, machineName?: string | null) {
    const rec = (deps.getHistory()?.workspaces ?? []).find((w) =>
      sameWorkspace(w.path, path) && (w.machine_name ?? null) === (machineName ?? null));
    if (rec?.runtime) {
      launch.value.image = rec.runtime.image;
      launch.value.network = rec.runtime.network as LaunchConfig["network"];
      launch.value.scope = rec.runtime.scope as LaunchConfig["scope"];
      lastRuntimeRef.value = rec.runtime;
    } else {
      launch.value = { ...DEFAULT_LAUNCH };
      lastRuntimeRef.value = null;
    }
    // Locally built preview installers can pin their matching runtime without
    // changing the shared latest tag or the image on a remote machine.
    if (!machineName && launch.value.image === DEFAULT_LAUNCH.image && import.meta.env.VITE_AISC_PREVIEW_IMAGE) {
      launch.value.image = import.meta.env.VITE_AISC_PREVIEW_IMAGE;
    }
    workspace.value = path;
    void runPreflight();
  }

  /** List workbench-owned runtimes in the workspace (conflict resolution). */
  async function loadConflicts() {
    conflictError.value = null;
    try {
      const res = await ipc.listRuntimes(workspace.value.trim(), "workbench");
      conflicts.value = res.runtimes;
    } catch (e) {
      conflictError.value = e as WorkbenchError;
      conflicts.value = [];
    }
  }

  function retryFromConflict() {
    conflicts.value = [];
    conflictError.value = null;
    preflight.value = null;
    runtimeId.value = ""; // re-discover (or fresh id) on the next preflight
    status.value = "preflight";
    void runPreflight();
  }

  // --- S2.2.a: multi-tab session lifecycle (03 §五/§六) ---

  /** Build tabs from TabRecords and open fresh sessions (new id, never
   * reattaching a PTY - 03 §六). Fresh start passes the fixed 4 records and
   * opens only the requested agents; layout restore passes the history
   * records and opens EVERY tab (O9, D-11: the lazy dormant-placeholder
   * scheme was removed — a reopened workspace restores its full layout
   * with live sessions immediately). */
  async function initTabs(
    records: TabRecord[],
    opts: {
      activeSavedId?: string | null;
      activeAgent?: LaunchAgent | null;
      openAgents?: LaunchAgent[];
    } = {}
  ) {
    lastRuntimeRef.value = {
      runtime_id: runtimeId.value,
      image: launch.value.image,
      network: launch.value.network,
      scope: launch.value.scope,
    };
    const { tabs: created, bySavedId } = tabsFromRecords(records);
    tabs.value = created;
    topicsTabOpen.value = false;
    ccSwitchUiTabOpen.value = false; // fresh tab set; the virtual tab never restores
    // G-17: open EVERY pane leaf (a restored split tab has several), each
    // through the same provider gate as + menu tabs - unconfigured claude/
    // codex restore as guide without a session (A-G08-3). `openAgents`
    // filters the pane types to open (fresh start opens only the requested).
    activeTabId.value = resolveActiveTabId(created, bySavedId, {
      activeSavedId: opts.activeSavedId,
      activeAgent: opts.activeAgent,
    });
    const gates: Promise<void>[] = [];
    // Session callbacks must update the reactive panes and tab observed by TabBar.
    for (const tab of tabs.value) {
      for (const leaf of listLeaves(tab.tree)) {
        if (opts.openAgents && !opts.openAgents.includes(leaf.sessionType)) continue;
        // bash/cc-switch open synchronously ("starting"); claude/codex await a
        // provider query. Wait for the latter so a restored claude/codex pane
        // resolves to guide/session BEFORE "ready" - never an idle flash
        // (G-17 feedback 2026-08-10). Bounded so a hung query can't block start.
        if (leaf.sessionType === "claude" || leaf.sessionType === "codex") {
          gates.push(maybeOpenPaneCreated(tab, leaf.paneId, leaf.sessionType));
        } else {
          void maybeOpenPaneCreated(tab, leaf.paneId, leaf.sessionType);
        }
      }
      syncProjection(tab);
    }
    if (gates.length > 0) {
      await Promise.race([
        Promise.all(gates),
        new Promise((resolve) => setTimeout(resolve, 1500)),
      ]);
    }
    status.value = "ready";
    scheduleSave();
    deps.onReady?.(); // 3c: the launcher materializes into a workspace here
  }

  function findTab(tabId: string): Tab | undefined {
    return tabs.value.find((t) => t.tabId === tabId);
  }

  // --- G-17 (Step 16): pane-aware session ops ---

  /** The active pane's live runtime (created on demand). */
  function activePane(tab: Tab): PaneRuntime {
    let p = tab.panes[tab.activePaneId];
    if (!p) {
      p = { sessionId: null, sessionState: "idle", exit: null };
      tab.panes[tab.activePaneId] = p;
    }
    return p;
  }

  /** Mirror the active pane onto the tab-level projection (sessionId/state/exit
   * + agent from the active leaf), so TabBar/sidebar/title/Terminal keep working
   * unchanged. Single-pane tabs are exact; split tabs show the active pane. */
  function syncProjection(tab: Tab) {
    const leaf = findLeaf(tab.tree, tab.activePaneId) ?? firstLeaf(tab.tree);
    if (leaf) {
      tab.agent = leaf.sessionType;
      // Tab-bar label follows the active leaf too: closing the bash pane off a
      // bash|claude split leaves a claude tab labelled Claude, not the stale
      // Bash set at creation time (03 §6.3 keeps agent + title in sync).
      tab.title = AGENT_TITLE[leaf.sessionType] ?? tab.title;
    }
    const p = tab.panes[tab.activePaneId];
    if (p) {
      tab.sessionId = p.sessionId;
      tab.sessionState = p.sessionState;
      tab.exit = p.exit;
    }
  }

  /** Set the active pane's session state and re-sync the projection. */
  function setActivePaneState(tab: Tab, patch: Partial<PaneRuntime>): void {
    Object.assign(activePane(tab), patch);
    syncProjection(tab);
  }

  /** b3: record ONE line when the tab's displayed state and the backend
   * runtimeState disagree — the evidence an intermittent-stuck report needs.
   * Observability only; reconciliation itself lives in
   * reconcileRunningIndicator(). */
  function logTabRuntimeMismatch(tab: Tab, paneId: string, p: PaneRuntime, backendState: RuntimeState) {
    const leaf = findLeaf(tab.tree, paneId);
    void ipc.logUiEvent?.(
      "tab_runtime_mismatch",
      "error",
      JSON.stringify({
        probe: "tab_runtime_mismatch",
        workspace: workspace.value,
        runtime_id: runtimeId.value,
        tab: tab.tabId,
        pane: paneId,
        engine: leaf?.sessionType ?? tab.agent,
        session: p.sessionId,
        // The two sides of the mismatch (b3 observation contract).
        display_state: p.sessionState,
        backend_runtime_state: backendState,
      }),
    );
  }

  /** b3: the PTY Exit event is the authoritative terminator (03 §五.2), but an
   * external stop (or a lost Exit event) can leave a tab showing `running`
   * while the backend observation already reports the runtime not-running.
   * Converge such panes to `disconnected` — the same transport_error shape
   * prepareConversationResume uses — so the running indicator can never
   * outlive the backend. Never auto-closes: without a real Exit reason that
   * would be a guess (PTY normal exit keeps finalizing via onTabSessionExit). */
  function reconcileRunningIndicator(backendState: RuntimeState) {
    if (!RUNTIME_NOT_RUNNING_STATES.includes(backendState)) return;
    for (const tab of tabs.value) {
      let changed = false;
      for (const [paneId, p] of Object.entries(tab.panes)) {
        if (!p.sessionId || !["running", "starting"].includes(p.sessionState)) continue;
        logTabRuntimeMismatch(tab, paneId, p, backendState);
        p.sessionState = "disconnected";
        p.exit = { reason: "transport_error", exitCode: null };
        changed = true;
      }
      if (changed) syncProjection(tab);
    }
  }

  /** The tab that owns a pane (pane id -> tab). */
  function tabForPane(paneId: string): Tab | undefined {
    return tabs.value.find((t) => t.panes[paneId]);
  }

  /** Total leaf count across all tabs (A-G17-6: <=8 per Runtime/Workbench). */
  function totalLeaves(): number {
    return tabs.value.reduce((n, t) => n + leafCount(t.tree), 0);
  }

  /** Total resource-holding panes (starting/running/closing; A-G17-6). */
  function totalResources(): number {
    return tabs.value.reduce(
      (n, t) =>
        n +
        Object.values(t.panes).filter((p) =>
          ["starting", "running", "closing"].includes(p.sessionState)
        ).length,
      0
    );
  }

  // --- G-17 (Step 16): split / close-pane / ratio ---

  /** Open a pane's session by id (fresh session_id, `starting`). The STORE owns
   * the session channel + output buffer so a Terminal remount (e.g. a split
   * restructuring the tree) never re-opens or drops the session (A-G17-2:
   * open failure keeps a failed pane). */
  async function openPane(
    tab: Tab,
    paneId: string,
    resumeConversationId?: string | null,
    forkSession = false,
    reconnecting = false,
  ) {
    if (!reconnecting && routeChange && findLeaf(tab.tree, paneId)?.sessionType === routeChange.agent) {
      await routeChange.done;
      if (!tabs.value.includes(tab)) return;
    }
    const p = tab.panes[paneId];
    if (!p || p.sessionState === "starting" || p.sessionState === "running") return;
    resumeConversationId ??= p.resumeConversationId;
    if (resumeConversationId) {
      forkSession = p.resumeForkSession ?? forkSession;
      p.resumeConversationId = resumeConversationId;
      p.resumeForkSession = forkSession;
    }
    const agent = findLeaf(tab.tree, paneId)?.sessionType;
    if (!agent || !runtimeId.value) return;
    if ((agent === "codex" || agent === "claude") && pausedProviders.value[agent]) {
      p.launchError = i18n.global.t("ccswitch.unknownProvider");
      p.sessionState = "failed";
      syncProjection(tab);
      return;
    }
    delete p.launchError;
    const sid = uuid();
    const startingWorkspace = workspace.value.trim();
    const startingRuntime = runtimeId.value;
    p.sessionId = sid;
    p.sessionState = "starting";
    p.exit = null;
    paneStreams.value[paneId] = []; // reset the per-pane output buffer
    paneByteCounts[paneId] = 0;
    paneOffsets[paneId] = [];
    streamCursor.value[paneId] = 0;
    paneStreamMeta.value[paneId] = { truncated: false, truncatedBytes: 0, headOffset: -1 };
    pendingChunks[paneId] = [];
    const openedAt = Date.now();
    paneLastActivityAt[paneId] = openedAt;
    paneLastFlushAt[paneId] = openedAt;
    paneLastWorkRecordsNotifyAt[paneId] = openedAt;
    lastProbeQueueDepth[paneId] = 0;
    probePhaseFor.set(paneId, { key: probePhaseKey("starting", sid), since: openedAt });
    syncProjection(tab);
    const ch = new Channel<PtyEvent>();
    ch.onmessage = (ev) => {
      // S1.4 (F-R04): a stale channel from a closed/reopened session must not
      // mutate the current pane. The pane's sessionId moves on reopen; events
      // belonging to an older session are dropped (and not counted as output
      // proving liveness).
      if (p.sessionId !== sid) return;
      if (ev.type === "output") {
        // First output proves the PTY is live: promote a `starting` pane to
        // running. The invoke response can lag the channel delivery, leaving
        // the tab bar on 启动中 while bash is already showing output
        // (G-17 feedback 2026-08-10).
        onTabOpenOk(paneId);
        paneLastActivityAt[paneId] = Date.now(); // b9: liveness for the stuck probe
        // b13 (D-4 实测): a provider CLI can mint a new conversation without a
        // Workbench openSession (the user types /new or chats in the terminal).
        // Throttle a Work Records push off PTY output so those sessions appear
        // without a manual refresh, matching the openSession lifecycle push.
        if (agent === "claude" || agent === "codex") {
          const now = Date.now();
          const lastNotify = paneLastWorkRecordsNotifyAt[paneId] ?? 0;
          if (now - lastNotify >= 5000) {
            paneLastWorkRecordsNotifyAt[paneId] = now;
            useWorkRecordsStore().notifySessionActivity(startingWorkspace);
          }
        }
        // S1.3: buffer into the non-reactive pending queue; a single rAF flush
        // applies budget + emits one reactive replacement. O2 (D-11): the raw
        // offset rides along for the spool ("load earlier output") anchor.
        (pendingChunks[paneId] ??= []).push({ b64: ev.bytes, offset: ev.offset });
        scheduleStreamFlush();
      } else if (ev.type === "exit") {
        // b7: delegate to the single exit path so the auto-close behavior
        // (and any future finalization logic) cannot drift from the inline
        // duplicate that used to live here.
        if (!p.exit) {
          if (reconnecting && ev.reason === "process_exit" && ev.exitCode !== 0) {
            // A native resume/bootstrap error must leave the retry target visible.
            reconnectingSessions.add(sid);
          }
          onTabSessionExit(paneId, ev.reason, ev.exitCode);
          reconnectingSessions.delete(sid);
        }
      } else if (ev.type === "error") {
        if (!TERMINAL_STATES.includes(p.sessionState)) {
          p.sessionState = "failed";
          syncProjection(tab);
        }
      }
    };
    try {
      if (p.topicId && (agent === "claude" || agent === "codex")) {
        await ipc.topicCall({ workspace: startingWorkspace, operation: "bind-session",
          id: p.topicId, sessionId: sid, agent });
        if (p.sessionId !== sid || !tab.panes[paneId] || workspace.value.trim() !== startingWorkspace
          || runtimeId.value !== startingRuntime || !tabs.value.includes(tab)) return;
      }
      await ipc.openSession(
        startingRuntime,
        sid,
        agent,
        startingWorkspace,
        ch,
        resumeConversationId ?? null,
        forkSession,
        ...(p.workingDirectory ? [p.workingDirectory] : []),
      );
      if (p.sessionId !== sid || !tab.panes[paneId]) return;
      // 2.2.0 b5 / U-1: a fresh provider session is the new-conversation
      // event (a fork also writes a new transcript, while a plain resume
      // reuses an existing one). Work Records refreshes off this session
      // lifecycle point, not off terminal output.
      if ((agent === "claude" || agent === "codex") && (!resumeConversationId || forkSession)) {
        useWorkRecordsStore().notifySessionActivity(startingWorkspace);
      }
      // v2.1.8 T4: remember the conversation this tab resumed so the
      // History panel can activate the live tab instead of re-resuming
      // (a second provider resume on a live session fails).
      // A fork tab becomes a new provider conversation; do not map it back
      // to the source id or later source resumes would activate the fork.
      if (resumeConversationId && !forkSession) {
        tab.resumeConversationId = resumeConversationId;
      }
      if (forkSession) {
        delete p.resumeConversationId;
        delete p.resumeForkSession;
      }
      if (p.sessionState === "starting") {
        p.sessionState = "running";
        syncProjection(tab);
      }
    } catch (error) {
      if (p.sessionId === sid && p.sessionState === "starting") {
        p.sessionState = "failed";
        p.launchError = (error as {message?: string})?.message ?? String(error);
        syncProjection(tab);
      }
    }
  }

  /** Split the tab's active pane, activating + opening the new pane. Refused
   * (tree unchanged) when the global leaf cap or the tree depth cap is hit
   * (A-G17-2/6); `sizeOk` is the pane's measured minimum size check (240x160,
   * evaluated by the UI before calling). */
  function splitTabPane(
    tabId: string,
    axis: SplitAxis,
    sessionType: LaunchAgent,
    sizeOk = true,
    targetPaneId?: string,
    workingDirectory?: string,
  ): string | null {
    const tab = findTab(tabId);
    if (!tab || !sizeOk) return null;
    // A-G17-6: leaf cap + resource cap (the new pane will hold a session).
    if (totalLeaves() >= MAX_PANES || totalResources() >= MAX_PANES) return null;
    const target = targetPaneId ?? tab.activePaneId;
    const newPaneId = uuid();
    const tree = splitLeaf(tab.tree, target, newPaneId, axis, sessionType, DEFAULT_RATIO);
    if (!tree) return null;
    tab.tree = tree;
    tab.panes[newPaneId] = { sessionId: null, sessionState: "idle", exit: null };
    if (workingDirectory) tab.panes[newPaneId].workingDirectory = workingDirectory;
    tab.activePaneId = newPaneId;
    syncProjection(tab);
    scheduleSave();
    void maybeOpenPaneCreated(tab, newPaneId, sessionType);
    return newPaneId;
  }

  /** G-12 gate for a freshly created/split pane (claude/codex may route to
   * guide before any session is opened). */
  async function maybeOpenPaneCreated(tab: Tab, paneId: string, agent: LaunchAgent) {
    if (agent === "claude" || agent === "codex") {
      const outcome = await loadProviderStatus(agent, true);
      const st = providerStatuses.value[agent];
      const p = tab.panes[paneId];
      if (!p || p.sessionState === "starting" || p.sessionState === "running") return;
      if (outcome !== "ok" || !st || ["not_configured", "login_required", "unknown"].includes(st.auth_status)) {
        p.sessionState = "guide";
        p.sessionId = null;
        syncProjection(tab);
        if (outcome !== "ok") void ensureProviderSettled(agent);
        return;
      }
    }
    void openPane(tab, paneId);
  }

  /** Manual-test fix (2026-09-07): the claude page's configured-gate must
   * NOT depend on the background poller's ladder cadence. A fresh tab's
   * first probe can be skipped (guards) or hit the cold-boot transient, and
   * the next poller tick was up to 30s away ("长时间未配置"). This dedicated
   * bounded retry loop (3s × 8) decouples the gate: providerStatuses flips
   * to configured → GuidePane's auto-open watch starts the session. */
  async function ensureProviderSettled(agent: "claude" | "codex"): Promise<boolean> {
    for (let i = 0; i < 8; i++) {
      if (runtimeState.value !== "running") return false;
      const r = await loadProviderStatus(agent);
      if (r === "ok") return true;
      await new Promise((res) => setTimeout(res, 3_000));
    }
    return false;
  }

  /** Set the tab's active pane and sync the projection (A-G17-5). */
  function setActivePane(tabId: string, paneId: string) {
    const tab = findTab(tabId);
    if (!tab || !tab.panes[paneId]) return;
    tab.activePaneId = paneId;
    syncProjection(tab);
    scheduleSave();
  }

  /** G-17: move keyboard focus to the spatial neighbor (Ctrl+arrows/hjkl).
   * Returns whether focus moved (no move = the caller lets the key fall through
   * to the terminal, e.g. Ctrl+h stays a backspace at a pane edge). */
  function navigatePane(tabId: string, dir: NavDir): boolean {
    const tab = findTab(tabId);
    if (!tab) return false;
    const target = navigateLeaf(tab.tree, tab.activePaneId, dir);
    if (!target) return false;
    setActivePane(tabId, target);
    return true;
  }

  /** Set a split's ratio by its key (divider drag/keyboard, A-G17-4). */
  function setSplitRatio(tabId: string, splitKeyId: string, ratio: number) {
    const tab = findTab(tabId);
    if (!tab) return;
    tab.tree = setRatioBySplitKey(tab.tree, splitKeyId, ratio);
    scheduleSave();
  }

  /** Close a pane: terminate its session, remove the leaf and compress the
   * parent split (A-G17-5). Closing the LAST pane keeps the tab with a single
   * dormant leaf of the same type (03 §6.1) instead of deleting the tab. */
  async function closePane(tabId: string, paneId: string) {
    const tab = findTab(tabId);
    if (!tab || !tab.panes[paneId]) return;
    const p = tab.panes[paneId];
    if (
      p.sessionId &&
      !TERMINAL_STATES.includes(p.sessionState) &&
      p.sessionState !== "closing"
    ) {
      p.sessionState = "closing";
      void ipc.closeSession(p.sessionId).catch(() => null);
    }
    const removed = removeLeaf(tab.tree, paneId);
    delete tab.panes[paneId];
    if (removed === null) {
      // Last pane: keep the tab as a single dormant leaf (same session type).
      const type = (findLeaf(tab.tree, paneId) ?? firstLeaf(tab.tree))?.sessionType ?? tab.agent;
      const newPaneId = uuid();
      tab.tree = singleLeaf(newPaneId, type);
      tab.panes[newPaneId] = { sessionId: null, sessionState: "idle", exit: null };
      tab.activePaneId = newPaneId;
    } else {
      tab.tree = removed;
      // Active pane may have been removed; fall back to the first leaf.
      if (!tab.panes[tab.activePaneId]) {
        tab.activePaneId = firstLeaf(tab.tree)?.paneId ?? "";
      }
    }
    syncProjection(tab);
    scheduleSave();
  }

  /** Open (or reopen) a tab's session: binds the tab's ACTIVE pane via the
   * store-owned session channel (openPane). G-17. v2.1.8 T4: an optional
   * resume conversation id applies to THIS open only (reopen flows pass
   * nothing and behave exactly as before). */
  function openTab(
    tabId: string,
    resumeConversationId?: string | null,
    forkSession = false,
  ) {
    const tab = findTab(tabId);
    if (!tab) return;
    activeTabId.value = tabId;
    void openPane(tab, tab.activePaneId, resumeConversationId, forkSession);
    scheduleSave();
  }

  /** Activate a tab; idle tabs are opened on first activation. */
  function reorderTab(sourceId: string, targetId: string) {
    const from = tabs.value.findIndex(tab => tab.tabId === sourceId);
    const to = tabs.value.findIndex(tab => tab.tabId === targetId);
    if (from < 0 || to < 0 || from === to) return;
    const [tab] = tabs.value.splice(from, 1);
    tabs.value.splice(to, 0, tab);
    scheduleSave();
  }

  function activateTab(tabId: string) {
    if (tabId === TOPICS_TAB_ID) { openTopicsTab(); return; }
    const tab = findTab(tabId);
    if (!tab) return;
    activeTabId.value = tabId;
    if (activePane(tab).sessionState === "idle") openTab(tabId);
    scheduleSave();
  }

  /** Reopen an exited/failed/disconnected tab with a fresh session. */
  function reopenTab(tabId: string) {
    openTab(tabId);
  }

  /** G-08 (Step 5): create a dynamic tab (A-G08-1/8). Refused beyond the
   * per-Runtime leaf cap. The tab opens immediately (Step 5c routes
   * unconfigured claude/codex to the guide state instead). v2.1.8 T4:
   * `resumeConversationId` rides to open_session for history resume. */
  function createTab(
    agent: LaunchAgent,
    resumeConversationId?: string | null,
    forkSession = false,
    collectionId?: string | null,
    topic?: { id: string; title: string; prompt: string },
    workingDirectory?: string,
  ): string | null {
    // G-17 (A-G17-6): the global leaf cap governs (a split tab holds >1 leaf).
    if (totalLeaves() >= MAX_PANES) return null;
    const tabId = uuid();
    tabs.value.push(newPaneTab(tabId, agent, AGENT_TITLE[agent], null));
    const createdPane = activePane(tabs.value[tabs.value.length - 1]);
    if (workingDirectory) createdPane.workingDirectory = workingDirectory;
    if (topic) Object.assign(createdPane, { topicId: topic.id, topicTitle: topic.title, openingPrompt: topic.prompt });
    if (resumeConversationId) {
      createdPane.resumeConversationId = resumeConversationId;
      createdPane.resumeForkSession = forkSession;
    }
    lastCreatedTabId.value = tabId;
    activeTabId.value = tabId;
    void maybeOpenCreated(tabId, agent, resumeConversationId, forkSession, collectionId);
    scheduleSave();
    return tabId;
  }

  /** G-08 (A-G08-2): claude/codex tabs first query their provider (deduped by
   * type). Unconfigured providers route the tab to the guide state without
   * calling open_session; bash/cc-switch open immediately.
   *
   * Step 8 (04 §三 rule table): login_required and unknown ALSO route to the
   * guide state (supersedes the 2026-08-10 decision that login_required opened
   * directly - the spec now requires the conservative flow). */
  async function startNewConversationAssociation(
    agent: LaunchAgent,
    collectionId?: string | null,
  ): Promise<PendingConversationAssociation | null> {
    if (agent !== "claude" && agent !== "codex") return null;
    try {
      const result = await ipc.conversationList(workspace.value.trim());
      await resolvePendingConversationAssociations(result.conversations);
      return {
        knownConversationIds: new Set(
          result.conversations
            .filter((item) => item.agent === agent)
            .map((item) => item.conversation_id.toLowerCase()),
        ),
        collectionId: collectionId ?? null,
      };
    } catch {
      return { knownConversationIds: null, collectionId };
    }
  }

  async function maybeOpenCreated(
    tabId: string,
    agent: LaunchAgent,
    resumeConversationId?: string | null,
    forkSession = false,
    collectionId?: string | null,
  ) {
    if (agent === "claude" || agent === "codex") {
      const outcome = await loadProviderStatus(agent, true);
      const st = providerStatuses.value[agent];
      const tab = findTab(tabId);
      if (!tab || activePane(tab).sessionState !== "idle") return;
      if (outcome !== "ok" || !st || ["not_configured", "login_required", "unknown"].includes(st.auth_status)) {
        setActivePaneState(tab, { sessionState: "guide" });
        if (outcome !== "ok") void ensureProviderSettled(agent);
        return;
      }
      if (!resumeConversationId) {
        const association = await startNewConversationAssociation(agent, collectionId);
        if (association) pendingConversationAssociations.set(tabId, association);
      }
    }
    openTab(tabId, resumeConversationId, forkSession);
  }

  /** b5: await the newly created tab's first launch result. A failed tracked
   * launch is removed so Work Records does not leave a dead label behind. */
  async function createTrackedTab(
    agent: LaunchAgent,
    collectionId?: string | null,
    workingDirectory?: string,
  ): Promise<{ tabId?: string; error?: string }> {
    const tabId = createTab(agent, null, false, collectionId, undefined, workingDirectory);
    if (!tabId) return { error: "tab-limit" };
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      const tab = findTab(tabId);
      const pane = tab ? activePane(tab) : null;
      if (!tab || !pane) break;
      if (pane.sessionState === "running") return { tabId };
      if (pane.sessionState === "failed") {
        const error = pane.launchError || "session open failed";
        await removeTab(tabId);
        return { error };
      }
      if (pane.sessionState === "guide") return { tabId, error: "provider-not-configured" };
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    return { tabId };
  }

  async function waitForTabSession(tabId: string | null): Promise<{ tabId?: string; error?: string }> {
    if (!tabId) return { error: "tab-missing" };
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      const tab = findTab(tabId);
      const pane = tab ? activePane(tab) : null;
      if (!tab || !pane) return { tabId, error: "tab-missing" };
      if (pane.sessionState === "running") return { tabId };
      if (pane.sessionState === "failed") {
        return { tabId, error: pane.launchError || "session open failed" };
      }
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    return { tabId };
  }

  /** v2.1.8 T4: a LIVE tab that already resumed this conversation. The
   * History panel activates it instead of spawning a duplicate resume —
   * the provider refuses a second resume of a live session (手测). */
  function findLiveResumeTab(conversationId: string): Tab | null {
    for (const tab of tabs.value) {
      const live = Object.values(tab.panes).some((p) =>
        p.resumeConversationId === conversationId && !p.resumeForkSession &&
        (p.sessionState === "running" || p.sessionState === "starting"));
      if (live) return tab;
    }
    return null;
  }

  function findRecoverableResumePane(conversationId: string): { tabId: string; paneId: string } | null {
    for (const tab of tabs.value) for (const [paneId, pane] of Object.entries(tab.panes)) {
      if (pane.resumeConversationId === conversationId && !pane.resumeForkSession &&
          ["idle", "guide", "failed", "disconnected", "exited"].includes(pane.sessionState)) return { tabId: tab.tabId, paneId };
    }
    return null;
  }

  async function restartWithNotice(ws: string, rid: string, inspected?: RuntimeSnapshot) {
    const before = inspected ?? await ipc.runtimeInspect(ws, rid);
    if (workspace.value.trim() !== ws || runtimeId.value !== rid) {
      throw new Error(i18n.global.t("history.viewer.workspaceChanged"));
    }
    if (launch.value.network === "host_proxy" && before.config?.network !== "host_proxy") {
      throw new Error(i18n.global.t("summary.network.unverified"));
    }
    if (before.socket_rebuild_required) {
      useToastStore().push(i18n.global.t("runtime.socketRebuild"), { durationMs: 8000 });
    }
    return ipc.runtimeRestart(ws, rid);
  }

  /** A local transcript can outlive Docker and its PTY. Inspect before the
   * provider gate; restart only this existing stopped runtime, never delete it. */
  async function prepareConversationResume(): Promise<void> {
    const requestWorkspace = workspace.value.trim();
    const requestRuntime = runtimeId.value;
    const generation = webServicesGeneration;
    if (!requestRuntime || !requestWorkspace) throw new Error(i18n.global.t("history.viewer.runtimeUnavailable"));
    let seq = ++requestSeq.value;
    let snap = await ipc.runtimeInspect(requestWorkspace, requestRuntime);
    if (workspace.value.trim() !== requestWorkspace || runtimeId.value !== requestRuntime || generation !== webServicesGeneration) throw new Error(i18n.global.t("history.viewer.workspaceChanged"));
    if (snap.state !== "running") {
      // A confirmed stopped container invalidates every old exec attachment.
      for (const tab of tabs.value) for (const pane of Object.values(tab.panes)) {
        if (["running", "starting"].includes(pane.sessionState)) {
          pane.sessionState = "disconnected";
          pane.exit = { reason: "transport_error", exitCode: null };
        }
        syncProjection(tab);
      }
      if (snap.state !== "stopped") throw new Error(i18n.global.t("history.viewer.runtimeUnavailable"));
      snap = await restartWithNotice(requestWorkspace, requestRuntime, snap);
      if (workspace.value.trim() !== requestWorkspace || runtimeId.value !== requestRuntime || generation !== webServicesGeneration) throw new Error(i18n.global.t("history.viewer.workspaceChanged"));
      seq = ++requestSeq.value;
    }
    if (snap.state !== "running") throw new Error(i18n.global.t("history.viewer.runtimeUnavailable"));
    applyRuntimeSnapshot(snap, seq);
    runtimeReady.value = true;
  }

  /** G-12 (Step 8): activate an existing cc-switch tab or create one -
   * shared by the sidebar auth action and the guide banner. */
  function openCcSwitch() {
    // b6 手测 #1（2026-10-19 用户裁定）：顶部页签只保留 bash/codex/claude。
    // 该入口与 Provider UI 同路——经 ccSwitchUiTabOpen 由 WorkspaceView
    // 的 watcher 重定向到左侧 rail 的供应商视图。
    openCcSwitchUiTab();
  }

  /** G-08: remove a tab entirely (× button). Live sessions are closed
   * best-effort (the PTY Exit event finalizes; Rust reaps); guide/idle tabs
   * have nothing to terminate. Active-tab focus falls to the right neighbor,
   * then the left, then the empty state (A-G08-6). */
  /** Close every live session in a tab's tree (tab × button; A-G17-6 full-path
   * recycle). Best-effort: the PTY Exit event finalizes; Rust reaps. */
  function closeTabSessions(tab: Tab) {
    for (const p of Object.values(tab.panes)) {
      if (
        p.sessionId &&
        !TERMINAL_STATES.includes(p.sessionState) &&
        p.sessionState !== "closing"
      ) {
        p.sessionState = "closing";
        void ipc.closeSession(p.sessionId).catch(() => null);
      }
    }
    syncProjection(tab);
  }

  async function resolvePendingConversationAssociations(conversations: ConversationSummary[]): Promise<number> {
    const live = tabs.value.flatMap(tab => Object.entries(tab.panes).flatMap(([paneId, pane]) => {
      const agent = findLeaf(tab.tree, paneId)?.sessionType;
      if ((agent !== "codex" && agent !== "claude") || !pane.sessionId ||
          !["running", "starting"].includes(pane.sessionState)) return [];
      return [{ tab, pane, paneId, agent }];
    }));
    for (const id of pendingConversationAssociations.keys()) {
      if (!findTab(id)) pendingConversationAssociations.delete(id);
    }
    if (!live.some(({tab, pane}) => !pane.resumeConversationId || pendingConversationAssociations.has(tab.tabId))) return 0;

    const sessionIds = new Map<string, string>();
    try {
      const response = await ipc.liveSessionConversations(workspace.value.trim(), runtimeId.value!);
      for (const rec of response.sessions) {
        if (rec.conversation_id) sessionIds.set(rec.agent + ":" + rec.session_id, rec.conversation_id);
      }
    } catch { /* Older runtimes can still resolve a single new transcript from its snapshot. */ }
    let resolved = 0;
    for (const {tab, pane, paneId, agent} of live) {
      if (!tabs.value.includes(tab) || !["starting", "running"].includes(pane.sessionState)) continue;
      const pending = pendingConversationAssociations.get(tab.tabId);
      const ownsPending = !!pending && paneId === tab.tabId;
      let native = pane.resumeConversationId || sessionIds.get(agent + ":" + pane.sessionId);
      const baseline = ownsPending && pending.knownConversationIds;
      if (!native && baseline && live.filter(l => l.agent === agent && !l.pane.resumeConversationId).length === 1) {
        const candidates = conversations.filter(c => c.agent === agent && c.resumable !== false && !c.parent_thread_id &&
          !baseline.has(c.conversation_id.toLowerCase()) &&
          !live.some(l => l.pane.resumeConversationId === c.conversation_id));
        if (candidates.length === 1) native = candidates[0].conversation_id;
      }
      if (!native) continue;
      if (pane.resumeConversationId !== native) resolved++;
      pane.resumeConversationId = native;
      if (tab.activePaneId === paneId || Object.keys(tab.panes).length === 1) tab.resumeConversationId = native;
      if (!ownsPending) continue;
      if (pending.collectionId) {
        if (!conversations.some(c => c.agent === agent && c.conversation_id === native)) continue;
        if (!await useWorkRecordsStore().addMember(pending.collectionId, agent, native, runtimeId.value)) continue;
      }
      pendingConversationAssociations.delete(tab.tabId);
    }
    return resolved;
  }

  /** b20 (T1) / b33 (D-23): report which of `members` are currently open in
   *  a live pane — without closing anything. Used to block deletion until the
   *  user closes the corresponding tab. Besides the id a pane was opened on,
   *  ask the backend which conversation each live PTY is on now: a `/new`
   *  session mints a new conversation without a new tab, so the pane's resume
   *  id alone would miss it. */
  async function liveConversationMembers(members: {agent: string; conversation_id: string}[]) {
    if (!members.length) return [];
    const targets = new Set(members.map(m => m.agent + ":" + m.conversation_id.toLowerCase()));
    const byTarget = new Map(members.map(m => [m.agent + ":" + m.conversation_id.toLowerCase(), m]));
    const live = new Map<string, {agent: string; conversation_id: string}>();
    const livePanes: {agent: LaunchAgent | undefined; pane: PaneRuntime}[] = [];
    for (const tab of tabs.value) {
      const panes = Object.entries(tab.panes);
      for (const [paneId, pane] of panes) {
        if (!pane.sessionId || !["starting", "running", "closing"].includes(pane.sessionState)) continue;
        const agent = findLeaf(tab.tree, paneId)?.sessionType;
        const native = pane.resumeConversationId || (panes.length === 1 ? tab.resumeConversationId : null);
        if (native) {
          const key = agent + ":" + native.toLowerCase();
          const member = targets.has(key) ? byTarget.get(key) : undefined;
          if (member) live.set(key, member);
        }
        if (agent === "claude" || agent === "codex") livePanes.push({agent, pane});
      }
    }
    // D-23: the live session record is the current-conversation source of
    // truth for provider CLIs that can switch conversations in place.
    if (livePanes.length && live.size < targets.size && workspace.value.trim() && runtimeId.value) {
      try {
        const response = await ipc.liveSessionConversations(workspace.value.trim(), runtimeId.value);
        const current = new Map<string, string>();
        for (const session of response.sessions) {
          if (session.conversation_id) {
            current.set(session.agent + ":" + session.session_id, session.conversation_id.toLowerCase());
          }
        }
        for (const { agent, pane } of livePanes) {
          const conversationId = current.get(agent + ":" + pane.sessionId);
          if (!conversationId) continue;
          const key = agent + ":" + conversationId;
          const member = targets.has(key) ? byTarget.get(key) : undefined;
          if (member) live.set(key, member);
        }
      } catch {
        /* best-effort: fall back to the resume-id check */
      }
    }
    return [...live.values()];
  }

  async function closeLiveConversationSessions(members: {agent: string; conversation_id: string}[]) {
    if (!members.length) return;
    const targets = new Set(members.map(m => m.agent + ":" + m.conversation_id.toLowerCase()));
    const closing = [];
    for (const tab of tabs.value) {
      const panes = Object.entries(tab.panes);
      for (const [paneId, pane] of panes) {
        if (!pane.sessionId || !["starting", "running", "closing"].includes(pane.sessionState)) continue;
        const agent = findLeaf(tab.tree, paneId)?.sessionType;
        const native = pane.resumeConversationId || (panes.length === 1 ? tab.resumeConversationId : null);
        if (native && targets.has(agent + ":" + native.toLowerCase())) {
          closing.push({tab, pane, sid: pane.sessionId});
        } else if (!native) {
          const known = pendingConversationAssociations.get(tab.tabId)?.knownConversationIds;
          if (members.some(m => m.agent === agent && !known?.has(m.conversation_id.toLowerCase()))) {
            throw new Error(i18n.global.t("workRecords.unidentifiedLive"));
          }
        }
      }
    }
    for (const {tab, pane, sid} of closing) {
      const previous = pane.sessionState;
      pane.sessionState = "closing";
      syncProjection(tab);
      try {
        const exit = await ipc.closeSession(sid);
        if (exit.reason === "transport_error") throw new Error();
      } catch {
        if (pane.sessionState === "closing") pane.sessionState = previous;
        syncProjection(tab);
        throw new Error(i18n.global.t("workRecords.stopFailed"));
      }
      if (Object.keys(tab.panes).length === 1 && tabs.value.includes(tab)) await removeTab(tab.tabId);
    }
  }

  async function removeTab(tabId: string) {
    const tab = findTab(tabId);
    if (!tab) return;
    closeTabSessions(tab);
    const idx = tabs.value.indexOf(tab);
    tabs.value.splice(idx, 1);
    if (activeTabId.value === tabId) {
      activeTabId.value = tabs.value[Math.min(idx, tabs.value.length - 1)]?.tabId ?? (topicsTabOpen.value ? TOPICS_TAB_ID : null);
    }
    scheduleSave();
  }

  // --- Stage 8e: the virtual cc-switch Provider UI tab (no session, never
  // persisted). The IDEA-1 Settings tab moved to the WORKSPACE layer (3d). ---

  function openTopicsTab(context?: { collectionId?: string; directory: string }) {
    if (context) topicLaunchContext.value = context;
    topicsTabOpen.value = true;
    activeTabId.value = TOPICS_TAB_ID;
  }

  function closeTopicsTab() {
    topicsTabOpen.value = false;
    if (activeTabId.value === TOPICS_TAB_ID) {
      activeTabId.value = tabs.value[tabs.value.length - 1]?.tabId ?? null;
    }
  }

  function openCcSwitchUiTab() {
    ccSwitchUiTabOpen.value = true;
    activeTabId.value = CC_SWITCH_UI_TAB_ID;
  }

  function closeCcSwitchUiTab() {
    ccSwitchUiTabOpen.value = false;
    if (activeTabId.value === CC_SWITCH_UI_TAB_ID) {
      activeTabId.value = tabs.value[tabs.value.length - 1]?.tabId ?? null;
    }
  }

  /** Close a running/starting tab: terminate the active pane's session. The PTY
   * Exit event (single authoritative signal, 03 §五.2) finalizes the state via
   * onTabSessionExit; close_session guarantees the child is reaped. */
  async function closeTab(tabId: string) {
    const tab = findTab(tabId);
    if (!tab) return;
    const p = activePane(tab);
    if (!p.sessionId) return;
    if (TERMINAL_STATES.includes(p.sessionState) || p.sessionState === "closing") return;
    p.sessionState = "closing";
    syncProjection(tab);
    try {
      await ipc.closeSession(p.sessionId);
    } catch {
      /* best-effort; Exit event still finalizes if the child is reaped */
    }
  }

  /** Pane-aware session callbacks: for a single-pane tab paneId === tabId, so
   * callers may pass either. */
  function onTabOpenOk(paneId: string) {
    const tab = tabForPane(paneId);
    if (!tab) return;
    const p = tab.panes[paneId];
    if (p && p.sessionState === "starting") {
      p.sessionState = "running";
      syncProjection(tab);
    }
  }

  function onTabOpenFail(paneId: string) {
    const tab = tabForPane(paneId);
    if (!tab) return;
    const p = tab.panes[paneId];
    if (!p || TERMINAL_STATES.includes(p.sessionState)) return; // already finalized
    p.sessionState = "failed";
    syncProjection(tab);
    // exit stays null; the Terminal writes the open error inline.
  }

  /** PTY Exit event (process_exit / user_close / transport_error). Applied
   * once per pane (idempotent) - duplicate Exit/terminate results merge. After
   * the pane state is committed, ack the backend so the terminal registry
   * entry can be evicted (03 §3.3.2; idempotent on both sides). */
  function onTabSessionExit(paneId: string, reason: string, exitCode: number | null) {
    const tab = tabForPane(paneId);
    if (!tab) return;
    const p = tab.panes[paneId];
    if (!p || p.exit) return; // first writer wins (03 §五.2)
    const exit: TabExit = { reason, exitCode };
    p.exit = exit;
    p.sessionState = reason === "transport_error" ? "disconnected" : "exited";
    syncProjection(tab);
    if (p.sessionId) {
      void ipc.ackSessionExit(p.sessionId).catch(() => null); // TTL sweeps if lost
    }
    // b7: a self-exited session (process_exit, or the user_close finalize
    // after tab ×) closes its UI instead of lingering as an exited banner
    // tab. transport_error/disconnected stays for diagnosis.
    if ((reason === "process_exit" || reason === "user_close") && !reconnectingSessions.has(p.sessionId ?? "")) {
      autoCloseExitedPane(tab, paneId);
    }
  }

  /** A native login change requires a fresh CLI in the same pane. Resolve every
   * current native ID and verify the completed conversations before stopping any. */
  async function switchAgentConnection(
    agent: "claude" | "codex", change: () => Promise<boolean>, reconnect = true,
    legacySwitch?: LegacyCodexSwitch, check?: ConnectionCheck,
  ): Promise<boolean> {
    const ws = workspace.value;
    const rt = runtimeId.value;
    const unavailable = () => new Error(i18n.global.t("ccswitch.sessionNotReady", {
      agent: agent === "codex" ? "Codex" : "Claude Code",
    }));
    if (routeChange || !rt || pausedProviders.value[agent]) throw unavailable();
    let release!: () => void;
    routeChange = { agent, done: new Promise<void>(resolve => { release = resolve; }) };
    const stopped: { tab: Tab; paneId: string; sid: string; conversation: string; legacy: boolean }[] = [];
    let choice: LegacyCodexChoice | null = null;
    let created: string | undefined;
    let changed = false;
    let attempted = false;
    let restored = false;
    let resumeInput: (() => void) | undefined;
    try {
      const panes = tabs.value.flatMap(tab => Object.entries(tab.panes)
        .filter(([id, pane]) => findLeaf(tab.tree, id)?.sessionType === agent &&
          ["starting", "running", "closing"].includes(pane.sessionState))
        .map(([paneId, pane]) => ({ tab, paneId, pane, sid: pane.sessionId })));
      if (panes.length && !reconnect) throw unavailable();
      const current = () => workspace.value === ws && runtimeId.value === rt && (check?.current() ?? true) && (legacySwitch?.current() ?? true);
      const readIdle = async () => {
        const { sessions } = await ipc.liveSessionConversations(ws, rt);
        if (!current()) throw unavailable();
        if (sessions.some(s => s.agent === agent && ["starting", "running", "closing"].includes(s.state ?? "") &&
            !panes.some(p => p.sid === s.session_id))) throw unavailable();
        return panes.map(({tab, paneId, pane, sid}) => {
          const matches = sessions.filter(s => s.session_id === sid && s.agent === agent);
          const native = matches[0];
          if (matches.length !== 1 || (check && native?.state !== "running")) throw unavailable();
          const legacy = agent === "codex" && native?.managed_codex === false && native.legacy_openai === true;
          if (agent === "codex" && native?.managed_codex === false && !(legacy && legacySwitch)) {
            throw new Error(i18n.global.t("ccswitch.legacyCodex"));
          }
          if (agent === "codex" && native?.managed_codex !== true && !legacy) throw unavailable();
          if (workspace.value !== ws || runtimeId.value !== rt || !tabs.value.includes(tab) ||
              tab.panes[paneId] !== pane || pane.sessionState !== "running" || !sid ||
              pane.sessionId !== sid || native?.native_idle !== true || !native.conversation_id) throw unavailable();
          return { tab, pane, paneId, sid, conversation: native.conversation_id, legacy };
        });
      };
      const prepared = check?.hot ? [] : await readIdle();
      const sources = prepared.filter(p => p.legacy);
      if (new Set(prepared.map(p => p.conversation)).size !== prepared.length) throw unavailable();
      await Promise.all(prepared.map(async p => {
        const result = await ipc.conversationPreflight(ws, p.conversation, agent);
        if (check && (result?.conversation_id !== p.conversation || result.agent !== agent)) throw unavailable();
      }));
      const managed = prepared.length > sources.length;
      if (check && !check.hot && panes.length) await check.verify(true, managed);
      if (!current()) throw unavailable();
      if (sources.length && legacySwitch) {
        choice = await legacySwitch.choose(sources.map(p => ({ conversation: p.conversation, title: p.tab.title })),
          prepared.length - sources.length);
        if (!choice) return false;
        if (!current() || !sources.some(p => p.conversation === choice!.conversation)) throw unavailable();
      } else if (check && !check.hot && !await check.confirm(prepared.length)) {
        return false;
      }
      if (panes.length) resumeInput = ipc.pauseSessionInputs(panes.flatMap(p => p.sid ? [p.sid] : []));
      if (!current() || tabs.value.some(tab => Object.entries(tab.panes).some(([id, pane]) =>
        findLeaf(tab.tree, id)?.sessionType === agent && ["starting", "running", "closing"].includes(pane.sessionState)
        && !panes.some(p => p.pane === pane)))) throw unavailable();
      if (check && panes.length) await check.verify(true, managed);
      const checked = prepared.length ? await readIdle() : prepared;
      if (checked.some((p, i) => p.conversation !== prepared[i]!.conversation || p.legacy !== prepared[i]!.legacy)) throw unavailable();
      for (const p of checked) {
        if (!current() || !tabs.value.includes(p.tab) || p.tab.panes[p.paneId] !== p.pane ||
            p.pane.sessionState !== "running" || p.pane.sessionId !== p.sid) throw unavailable();
        reconnectingSessions.add(p.sid);
        p.pane.resumeConversationId = p.conversation;
        p.pane.resumeForkSession = false;
        const exit = await ipc.closeSession(p.sid);
        if (exit.reason === "transport_error") throw unavailable();
        onTabSessionExit(p.paneId, exit.reason, exit.exit_code);
        stopped.push(p);
      }
      if (!current()) throw unavailable();
      attempted = true;
      const success = await change().catch(error => {
        if (!check) throw error;
        return false;
      });
      if (check && (panes.length || !success)) {
        const actual = await check.verify(false, managed).catch(() => {
          if (workspace.value === ws && runtimeId.value === rt) {
            pausedProviders.value[agent] = agent === "codex" && managed ? "unified" : "unknown";
            holds.set(agent, resumeInput ?? (() => {}));
            resumeInput = undefined;
          }
          throw new Error(i18n.global.t("ccswitch.unknownProvider"));
        });
        restored = actual === "previous";
        changed = !restored;
        if (!success || restored) throw new Error(i18n.global.t("ccswitch.switchIncomplete"));
      } else {
        changed = success;
      }
      if (changed && choice && legacySwitch) {
        const source = sources.find(p => p.conversation === choice!.conversation)!;
        if (!current() || !tabs.value.includes(source.tab) || source.tab.panes[source.paneId] !== source.pane) throw unavailable();
        try {
          const result = await ipc.createCodexThread(ws, rt, legacySwitch.provider, choice.text, source.pane.workingDirectory);
          if (!result.conversation_id || prepared.some(p => p.conversation === result.conversation_id)) throw unavailable();
          created = result.conversation_id;
          useWorkRecordsStore().notifySessionActivity(ws);
        } catch {
          throw new Error(i18n.global.t("ccswitch.newThreadFailed"));
        }
      }
    } finally {
      resumeInput?.();
      reconnectingSessions.clear();
      // Reopen only with a confirmed route. If the switch failed the retained
      // pane still carries its exact native resume target for an explicit retry.
      try {
        if ((changed || restored || !attempted) && workspace.value === ws && runtimeId.value === rt) {
          for (const p of stopped) {
            if (tabs.value.includes(p.tab) && p.tab.panes[p.paneId]?.sessionId === p.sid) {
              let resume = p.conversation;
              if (changed && p.legacy) {
                if (!created || choice?.conversation !== p.conversation) continue;
                resume = created;
                // The native thread has its own identity. Drop automatic topic bootstrap data.
                const pane = p.tab.panes[p.paneId]!;
                delete pane.topicId;
                delete pane.topicTitle;
                delete pane.openingPrompt;
                if (p.paneId === p.tab.tabId) pendingConversationAssociations.delete(p.tab.tabId);
                pane.resumeConversationId = resume;
                if (p.tab.activePaneId === p.paneId) p.tab.resumeConversationId = resume;
              }
              await openPane(p.tab, p.paneId, resume, false, true);
            }
          }
          const failures = stopped.filter(p => (!p.legacy || (created && p.conversation === choice?.conversation)) &&
            p.tab.panes[p.paneId]?.sessionState !== "running");
          if (failures.length) {
            const causes = failures.map(p => p.tab.panes[p.paneId]?.launchError).filter(Boolean);
            throw new Error([i18n.global.t("ccswitch.resumeFailed"), ...causes].join(" "));
          }
          if (created) {
            const source = stopped.find(p => p.conversation === choice?.conversation);
            if (!source || !tabs.value.includes(source.tab) ||
                source.tab.panes[source.paneId]?.resumeConversationId !== created) {
              throw new Error(i18n.global.t("ccswitch.newSaved"));
            }
            if (legacySwitch?.current()) {
              setActivePane(source.tab.tabId, source.paneId);
              activateTab(source.tab.tabId);
            }
          }
        }
      } finally {
        routeChange = null;
        release();
      }
    }
    return changed;
  }

  function readLegacyCodexPage(conversation: string, before?: number) {
    return ipc.conversationRead(workspace.value, conversation, "codex", 50, before);
  }

  /** b7: remove a pane whose session reached a clean exit. A single-pane tab
   * is removed like removeTab (focus falls to the neighbor); a split loses
   * only the exited leaf - no dormant leaf, because A-G17-5 covers
   * user-initiated closes, not self-exits. The session is already terminal,
   * so no close_session is sent; the Exit ack lets Rust reap. */
  function autoCloseExitedPane(tab: Tab, paneId: string) {
    const p = tab.panes[paneId];
    if (!p || p.sessionState !== "exited") return;
    if (tab.tree.kind === "pane") {
      const idx = tabs.value.indexOf(tab);
      tabs.value.splice(idx, 1);
      if (activeTabId.value === tab.tabId) {
        activeTabId.value = tabs.value[Math.min(idx, tabs.value.length - 1)]?.tabId ?? (topicsTabOpen.value ? TOPICS_TAB_ID : null);
      }
    } else {
      const removed = removeLeaf(tab.tree, paneId);
      delete tab.panes[paneId];
      if (removed !== null) {
        tab.tree = removed;
        if (!tab.panes[tab.activePaneId]) {
          tab.activePaneId = firstLeaf(tab.tree)?.paneId ?? "";
        }
      }
      syncProjection(tab);
    }
    scheduleSave();
  }

  /** Ensure the runtime is ready per preflight's recommended_action (start /
   * reuse / restart). Returns false for resolve_conflict (Start is disabled by
   * the config gate; defensive). Used by startFromSummary.
   * Control ops bump the request seq so in-flight stale polls are superseded
   * (04 §六.2). */
  async function ensureRuntime(): Promise<boolean> {
    const report = preflight.value;
    if (!report) return false;
    const ws = workspace.value.trim();
    const selected = launch.value.network;
    const host = selected === "host_proxy";
    const stillCurrent = (id: string) => workspace.value.trim() === ws && runtimeId.value === id
      && launch.value.network === selected && preflight.value === report;
    const hostReuse = host && report.recommended_action === "reuse" && report.matching_runtime_id;
    if (report.recommended_action === "start" || hostReuse) {
      if (hostReuse) runtimeId.value = hostReuse;
      status.value = "starting";
      const id = runtimeId.value;
      const started = await ipc.startRuntime(
        workspace.value.trim(),
        runtimeId.value,
        launch.value.image,
        launch.value.network,
        launch.value.scope
      );
      if (!stillCurrent(id)) return false;
      if (started?.config?.network && started.config.network !== selected) {
        throw new Error(i18n.global.t("summary.network.unverified"));
      }
      if (host) {
        if (!started?.ready || started.state !== "running" || started.runtime_id !== id
          || started.config?.network !== selected || !sameWorkspace(started.config.workspace, ws)
          || !/^[0-9a-f]{64}$/.test(started.container_id ?? "")) {
          throw new Error(i18n.global.t("summary.network.unverified"));
        }
        const observed = await ipc.runtimeInspect(ws, id);
        if (!stillCurrent(id)) return false;
        if (observed.stale || observed.state !== "running" || observed.runtime_id !== id
          || observed.config.network !== selected || !sameWorkspace(observed.config.workspace, ws)
          || observed.container_id !== started.container_id) {
          throw new Error(i18n.global.t("summary.network.unverified"));
        }
        applyRuntimeSnapshot(observed, ++requestSeq.value);
      }
      runtimeState.value = "running";
      // Generation boundary: supersede any in-flight poll observations.
      lastAppliedSeq.value = ++requestSeq.value;
      revision.value += 1;
      // Post-launch grace: see applyRuntimeSnapshot — a not_found read in
      // the first 15s is an engine/registry race, not a real observation.
      launchedGuardUntil = Date.now() + 15_000;
    } else if (report.recommended_action === "reuse" && report.matching_runtime_id) {
      runtimeId.value = report.matching_runtime_id;
      status.value = "starting";
      runtimeState.value = "running";
      lastAppliedSeq.value = ++requestSeq.value;
      revision.value += 1;
    } else if (report.recommended_action === "restart" && report.matching_runtime_id) {
      runtimeId.value = report.matching_runtime_id;
      status.value = "starting";
      const seq = ++requestSeq.value;
      const id = runtimeId.value;
      const snap = await restartWithNotice(ws, id);
      if (!stillCurrent(id)) return false;
      if (host && (snap.runtime_id !== id || snap.state !== "running" || snap.stale
        || !sameWorkspace(snap.config.workspace, ws) || !/^[0-9a-f]{64}$/.test(snap.container_id)
        || snap.config.network !== selected)) {
        throw new Error(i18n.global.t("summary.network.unverified"));
      }
      applyRuntimeSnapshot(snap, seq);
    } else {
      return false; // resolve_conflict - Start disabled, defensive
    }
    return true;
  }

  /** b35 (D-25): after a proxy-mode container is up, probe the mihomo
   *  mixed-port. Not connected -> a toast AFTER the container started, as the
   *  ticket requires. Best-effort: an older image without the probe action (or
   *  a transient exec failure) never blocks the launched workspace. */
  async function probeProxyConnectivity(): Promise<void> {
    const wsPath = workspace.value.trim();
    const rid = runtimeId.value;
    if (!wsPath || !rid) return;
    try {
      const result = await ipc.proxyNodes(wsPath, rid, "probe");
      if (workspace.value.trim() !== wsPath || runtimeId.value !== rid || launch.value.network !== "proxy") return;
      if (result?.connected === true) {
        void ipc.logUiEvent?.("proxy_probe", "ok");
      } else if (result?.connected === false) {
        useToastStore().error(i18n.global.t("runtime.proxyNotConnected"));
        void ipc.logUiEvent?.("proxy_probe", "error", "AISC_ERR_PROXY_NOT_CONNECTED");
      }
    } catch {
      /* older image / transient exec failure: nothing actionable to report */
    }
  }

  /** Start/reuse/restart the runtime then open tabs. Shared by the normal
   * Start (one tab) and 恢复布局 (history tabs, 02 §2.3). */
  async function launchRuntime(
    records: TabRecord[],
    opts: {
      activeSavedId?: string | null;
      activeAgent?: LaunchAgent | null;
      openAgents?: LaunchAgent[];
    } = {}
  ) {
    error.value = null;
    cancelInspect.value = null;
    startTimerTick();
    const timer = startTimer;
    const report = preflight.value;
    const ws = workspace.value.trim();
    const selected = launch.value.network;
    const obsolete = () => preflight.value !== report || !sameWorkspace(workspace.value, ws)
      || launch.value.network !== selected;
    try {
      const ok = await ensureRuntime();
      if (obsolete()) {
        if (timer === startTimer) stopTimer();
        return;
      }
      if (!ok) {
        stopTimer();
        status.value = "conflict";
        void ipc.logUiEvent?.("launch", "error", "WB_ERR_RUNTIME_CONFLICT");
        void loadConflicts();
        return;
      }
      stopTimer();
      runtimeReady.value = true;
      // runtime-lifecycle-ux Stage 3 (01 §2.1): materialize = claim the
      // workspace lease; the Rust supervisor starts heartbeating (never JS
      // timers — they throttle under tray-hide). A claim loss after this
      // surfaces via the workspace-lease-conflict event; failure here is
      // logged, not fatal (the next reconcile short-circuits us out).
      try {
        await ipc.leaseClaim(workspace.value.trim());
      } catch (e) {
        void ipc.logUiEvent?.("lease_claim", "error", (e as WorkbenchError)?.code ?? undefined);
      }
      if (obsolete()) return;
      await initTabs(records, opts);
      // b35 (D-25): proxy-mode launches probe connectivity once the container
      // is up; a negative result surfaces as a toast without blocking tabs.
      if (launch.value.network === "proxy") void probeProxyConnectivity();
      void ipc.logUiEvent?.("launch", "ok");
    } catch (e) {
      if (obsolete()) {
        if (timer === startTimer) stopTimer();
        return;
      }
      stopTimer();
      const err = e as WorkbenchError;
      void ipc.logUiEvent?.("launch", "error", err?.code ?? undefined);
      if (err?.code === "WB_ERR_CLI_CANCELLED") {
        await handleCancelledStart();
      } else {
        status.value = "error";
        error.value = err;
      }
    }
  }

  /** Manual-test r4 #1: single source of truth for "launch is allowed".
   * Previously the LaunchSummary button gated on its own local computed
   * while the G-08 Enter shortcut called startFromSummary directly — a moved
   * workspace folder launched anyway and docker's `-v` bind silently
   * recreated the missing host path as an empty dir. The button, the
   * shortcut, and the store action now all consume THIS computed. */
  const startEnabled = computed(() => {
    if (!preflight.value) return false;
    const selected = launch.value.network;
    const observed = (preflight.value.spec as { network?: string } | null)?.network;
    if (observed && observed !== selected) return false;
    const network = preflight.value.checks.find((c) => c.id === "network");
    if (network?.status === "fail") return false;
    if (selected === "host_proxy" && (observed !== selected || network?.status !== "pass"
      || (preflight.value.recommended_action === "start" && !preflight.value.can_start))) return false;
    const action = preflight.value.recommended_action ?? "start";
    if (!["start", "reuse", "restart"].includes(action)) return false;
    const imageFail = preflight.value.checks.find((c) => c.id === "image");
    const imageMissing =
      imageFail?.status === "fail" && action !== "reuse";
    const hardBlocking = preflight.value.checks.some(
      (c) => c.status === "fail" && (c.id === "workspace" || c.id === "docker")
    );
    return !hardBlocking && !imageMissing;
  });

  async function startFromSummary() {
    if (!preflight.value) return;
    if (!startEnabled.value) return;
    // O9 r2 (D-11, user ruling 2026-09-02): NO layout restore at all —
    // closing the workspace closes it; reopening always starts FRESH from
    // the G-08 single Bash tab. (r1 restored the layout in full after the
    // lazy scheme was cut; the user then ruled restore itself unwanted.)
    // The history layout record stays saved (harmless diagnostics) but has
    // no consumer on the start path; more tabs come from the + menu.
    const records: TabRecord[] = [
      { tab_id: uuid(), agent: "bash", title: AGENT_TITLE["bash"], position: 0 },
    ];
    await launchRuntime(records, { openAgents: ["bash"], activeAgent: "bash" });
  }

  async function handleCancelledStart() {
    // 02 §八: cancel -> inspect -> report real state + keep/stop.
    try {
      const snap = await ipc.runtimeInspect(workspace.value.trim(), runtimeId.value);
      cancelInspect.value = snap;
    } catch {
      cancelInspect.value = null;
    }
    status.value = "cancelled";
  }

  async function cancelStart() {
    try {
      await ipc.cancelRuntimeStart(runtimeId.value);
    } catch {
      /* swallow; startFromSummary will resolve with cancelled */
    }
  }

  /** runtime-lifecycle-ux Stage 3 (01 §2.2/§7): the ephemeral teardown —
   * stop -> inspect-verify -> REMOVE (container + registry) -> release the
   * workspace lease. Idempotent (not_found is success); failures throw for
   * the caller to log — a leftover is auto-recycled by the next reconcile,
   * never re-surfaced as a user-facing conflict. */
  async function teardownRuntimeAndRelease(wsPath: string, rid: string): Promise<void> {
    if (!rid) {
      void ipc.leaseRelease(wsPath).catch(() => null);
      return;
    }
    const snap = await ipc.stopRuntime(wsPath, rid);
    // Only trust an observation: inspect until stopped/not_found.
    if (["running", "stopping", "unknown"].includes(snap.state)) {
      const insp = await ipc.runtimeInspect(wsPath, rid);
      if (!["stopped", "not_found"].includes(insp.state)) {
        throw {
          code: "WB_ERR_RUNTIME_NOT_STOPPED",
          message: i18n.global.t("runtime.notStopped", { state: insp.state }),
          technical_detail: null,
          retryable: true,
          action: "retry",
        } as WorkbenchError;
      }
    }
    // remove is idempotent (not_found -> success); force covers a racing
    // start between the stop above and here.
    await ipc.removeRuntime(wsPath, rid, true);
    // b6 手测 #3：leaseRelease 必须 await——fire-and-forget 会让「关闭工作区
    // 后立刻重进」撞上自己的未过期租约（active_same_instance 且 launcher 无
    // 可聚焦实例 → 误入阻断页；重启 Workbench 才恢复）。release 是快速本地
    // 操作，放在后台清理链路内等待不破坏「视觉即时关闭」。
    await ipc.leaseRelease(wsPath).catch(() => null);
  }

  async function keepCancelledRuntime() {
    // Keep the runtime, return to summary (it will show as reuse next preflight).
    cancelInspect.value = null;
    preflight.value = null;
    status.value = "preflight";
    void runPreflight();
  }

  async function stopCancelledRuntime() {
    if (!runtimeId.value) return;
    try {
      await teardownRuntimeAndRelease(workspace.value.trim(), runtimeId.value);
    } catch {
      /* best-effort: next reconcile auto-recycles the leftover */
    }
    cancelInspect.value = null;
    resetWorkspace();
    status.value = "picker";
  }

  async function stopRuntime() {
    const live = tabs.value.filter(
      (t) => t.sessionState === "running" || t.sessionState === "starting"
    );
    const ok = await confirm(
      live.length > 0
        ? i18n.global.t("runtime.stopWithSessions", { count: live.length })
        : i18n.global.t("runtime.stopPlain")
    );
    if (!ok) return;
    status.value = "stopping";
    // G-07 (2026-08-10): persist the CURRENT tab layout before it is cleared
    // below - if the 300ms debounce had not fired yet, clearing tabs would lose
    // this session's layout and 恢复布局 would fall back to a previous one.
    await deps.flushSave();
    // Staged concurrent stop (03 §4.2): start every session close in
    // parallel, but do not wait for all of them - wait at most 400ms for the
    // terminate CLI spawns, then stop the runtime (container-side sessions
    // are considered terminated once stop confirms; Rust keeps reaping the
    // local PTY children). Stop is confirmed by a follow-up inspect.
    const closing = tabs.value.filter(
      (t) => t.sessionId && !TERMINAL_STATES.includes(t.sessionState) && t.sessionState !== "closing"
    );
    const closePromises = closing.map((t) => ipc.closeSession(t.sessionId!).catch(() => null));
    await Promise.race([
      Promise.all(closePromises),
      new Promise((resolve) => setTimeout(resolve, 400)),
    ]);
    tabs.value = [];
    activeTabId.value = null;
    topicsTabOpen.value = false;
    ccSwitchUiTabOpen.value = false;
    try {
      // runtime-lifecycle-ux Stage 3: stop-only became the ephemeral teardown
      // (stop -> verify -> remove -> lease release) — a manually stopped
      // workspace leaves nothing behind to conflict with the next launch.
      await teardownRuntimeAndRelease(workspace.value.trim(), runtimeId.value);
    } catch (e) {
      status.value = "error";
      error.value = e as WorkbenchError;
      void ipc.logUiEvent?.("stop", "error", (e as WorkbenchError)?.code ?? undefined);
      return;
    }
    runtimeId.value = "";
    runtimeReady.value = false;
    runtimeState.value = "unknown";
    runtimeSnapshot.value = null;
    freshness.value = "unknown";
    inspectInFlight.value = false;
    requestSeq.value = 0;
    lastAppliedSeq.value = 0;
    revision.value = 0;
    clearProviderStatuses();
    // svc-4: stop/remove immediately clears any openable service state.
    clearWebServices();
    preflight.value = null;
    status.value = "picker";
    void ipc.logUiEvent?.("stop", "ok");
  }

  /** B-05 (terminal stability): a rejected resize_session on the shared
   *  timeline. Store choke point per the P4.5 layer contract — components
   *  never import logUiEvent directly. */
  function logTerminalResizeError(code?: string): void {
    void ipc.logUiEvent?.("terminal_resize", "error", code);
  }

  /** O3 (opt-batch, D-11): renderer-path telemetry — WebGL mount outcome,
   * construction failure, and runtime context loss each land on the shared
   * timeline with the GPU probe summary (WEBGL_debug_renderer_info; software
   * rasterizers are the low-end-device signal). Same layer contract as
   * logTerminalResizeError. B0 adds theme_remount (WebglAddon recycled on
   * theme switch so the glyph atlas rebuilds — see Terminal.vue B0 note). */
  function logRendererEvent(
    kind: "mount" | "context_loss" | "theme_remount",
    outcome: "ok" | "error",
    detail?: string,
  ): void {
    void ipc.logUiEvent?.(`renderer_${kind}`, outcome, detail);
  }

  /** b9 (D-8): drop per-pane probe bookkeeping. With a `livePaneIds` set only
   *  entries for closed panes are removed; `null` clears everything (workspace
   *  reset). Pane ids are never reused, so either way a dropped entry is gone
   *  for good. Shared by the stuck probe and the reset path. */
  function prunePaneBookkeeping(
    livePaneIds: Set<string> | null,
    records: Record<string, unknown>[],
    maps: Map<string, unknown>[] = [],
  ): void {
    for (const record of records) {
      for (const k of Object.keys(record)) {
        if (!livePaneIds || !livePaneIds.has(k)) delete record[k];
      }
    }
    for (const map of maps) {
      if (!livePaneIds) {
        map.clear();
        continue;
      }
      for (const k of map.keys()) if (!livePaneIds.has(k)) map.delete(k);
    }
  }

  /** b9 (D-8): drop all per-pane probe bookkeeping (pane ids are never reused). */
  function resetStuckProbeState(): void {
    prunePaneBookkeeping(
      null,
      [paneLastActivityAt, paneLastFlushAt, paneLastWorkRecordsNotifyAt, lastProbeQueueDepth],
      [probePhaseFor],
    );
    loggedStuckKeys.clear();
  }

  /** b9 (D-8): snapshot every open tab/pane for stuck diagnosis. Reads the
   * live store (queue depth / activity timings); classification is pure in
   * features/terminal/stuckProbe.ts. Safe to call at any time — it only
   * observes. */
  function probeStuckTabs(
    now: number = Date.now(),
    thresholds: TabStuckThresholds = DEFAULT_TAB_STUCK_THRESHOLDS,
  ): TabStuckReport {
    const panes: ProbePaneInput[] = [];
    const livePaneIds = new Set<string>();
    for (const tab of tabs.value) {
      for (const [paneId, p] of Object.entries(tab.panes)) {
        livePaneIds.add(paneId);
        const key = probePhaseKey(p.sessionState, p.sessionId);
        const phase = probePhaseFor.get(paneId);
        if (!phase || phase.key !== key) {
          // State/session changed since the last observation: restart the age.
          probePhaseFor.set(paneId, { key, since: now });
        }
        const leaf = findLeaf(tab.tree, paneId);
        panes.push({
          tabId: tab.tabId,
          paneId,
          engine: leaf?.sessionType ?? tab.agent,
          active: tab.tabId === activeTabId.value && paneId === tab.activePaneId,
          sessionId: p.sessionId,
          state: p.sessionState,
          exit: p.exit,
          stateSinceAt: probePhaseFor.get(paneId)!.since,
          lastActivityAt: paneLastActivityAt[paneId] ?? null,
          lastFlushAt: paneLastFlushAt[paneId] ?? null,
          queueDepth: (pendingChunks[paneId] ?? []).length,
          previousQueueDepth: lastProbeQueueDepth[paneId] ?? 0,
        });
      }
    }
    // Pane ids are never reused; prune bookkeeping for closed panes.
    prunePaneBookkeeping(
      livePaneIds,
      [lastProbeQueueDepth, paneLastActivityAt, paneLastFlushAt],
      [probePhaseFor],
    );

    const report = buildTabStuckReport(
      {
        workspace: workspace.value,
        runtimeId: runtimeId.value,
        runtimeState: runtimeState.value,
        activeTabId: activeTabId.value,
        visible: typeof document === "undefined" || !document.hidden,
      },
      panes,
      now,
      thresholds,
    );
    for (const p of panes) lastProbeQueueDepth[p.paneId] = p.queueDepth;
    return report;
  }

  /** b9 (D-8): watchdog entry — logs each stuck episode ONCE onto the shared
   * UI timeline (JSONL, tailed by the diagnostic bundle). The dedupe key
   * clears when the pane recovers, so a later episode logs again. Driven by
   * the runtime poll loop. */
  function logTabStuckProbeIfNeeded(
    now: number = Date.now(),
    thresholds: TabStuckThresholds = DEFAULT_TAB_STUCK_THRESHOLDS,
  ): TabStuckReport {
    const report = probeStuckTabs(now, thresholds);
    const activeKeys = new Set<string>();
    for (const finding of report.stuck) {
      const key = [
        finding.tabId,
        finding.paneId,
        finding.reason,
        finding.state,
        finding.sessionId ?? "none",
      ].join(":");
      activeKeys.add(key);
      if (loggedStuckKeys.has(key)) continue;
      loggedStuckKeys.add(key);
      void ipc.logUiEvent?.("tab_stuck_probe", "error", formatTabStuckLog(finding, report));
    }
    for (const key of [...loggedStuckKeys]) if (!activeKeys.has(key)) loggedStuckKeys.delete(key);
    return report;
  }

  return {
    id,
    status,
    error,
    workspace,
    runtimeId,
    runtimeReady,
    preflight,
    reconcile,
    logTerminalResizeError,
    logRendererEvent,
    probeStuckTabs,
    logTabStuckProbeIfNeeded,
    launch,
    showAdvanced,
    startElapsedMs,
    cancelInspect,
    buildStatus,
    buildLog,
  buildProgress,
  buildLogPath,
  revealBuildLog,
    buildTag,
    buildError,
    buildWarnings,
    buildStartedAt,
    buildFinishedAt,
    buildDurationMs,
    tabs,
    activeTabId,
    topicsTabOpen,
    topicLaunchContext,
    openTopicsTab,
    closeTopicsTab,
    ccSwitchUiTabOpen,
    openCcSwitchUiTab,
    closeCcSwitchUiTab,
    runtimeState,
    runtimeSnapshot,
    conflicts,
    conflictError,
    freshness,
    inspectInFlight,
    providerStatuses,
    providerError,
    providerInFlight,
    webServices,
    webServicesError,
    webServicesInFlight,
    refreshWebServices,
    openWebService,
    resolveWebServiceUrl,
    clearWebServices,
    buildPatch,
    pickWorkspace,
    backToPicker,
    startBuild,
    cancelBuild,
    backToSummaryFromBuild,
    runPreflight,
    recomputePreflightNeeded,
    refreshImagePreflight,
    startDockerAndRepreflight,
    dockerStarting,
    dockerStartedAt,
    startFromSummary,
    startEnabled,
    cancelStart,
    keepCancelledRuntime,
    stopCancelledRuntime,
    stopRuntime,
    teardownRuntimeAndRelease,
    initTabs,
    openTab,
    splitTabPane,
    closePane,
    switchAgentConnection, pausedProviders, releaseProvider,
    readLegacyCodexPage,
    setActivePane,
    navigatePane,
    setSplitRatio,
    paneStreams,
    paneStreamMeta,
    streamCursor,
    activateTab,
    reorderTab,
    closeTab,
    reopenTab,
    createTab,
    createTrackedTab,
    waitForTabSession,
    lastCreatedTabId,
    findLiveResumeTab,
    findRecoverableResumePane,
    prepareConversationResume,
    resolvePendingConversationAssociations,
    liveConversationMembers,
    closeLiveConversationSessions,
    removeTab,
    openCcSwitch,
    onTabOpenOk,
    onTabOpenFail,
    onTabSessionExit,
    applyRuntimeSnapshot,
    markStale,
    refreshRuntime,
    refreshRuntimeLight,
    userRefreshInFlight,
    loadProviderStatus,
    clearProviderStatuses,
    selectRecentWorkspace,
    loadConflicts,
    retryFromConflict,
    resetWorkspace,
    dispose,
  };
}

/** One workspace instance's full runtime surface (state refs + actions). */
export type WorkspaceRuntime = ReturnType<typeof createWorkspaceRuntime>;

