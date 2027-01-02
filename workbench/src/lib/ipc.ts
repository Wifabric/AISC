/** Typed wrappers over the Workbench Tauri commands (S1.2-S1.4). */
import { Channel, invoke } from "@tauri-apps/api/core";
import type {
  AckResult,
  BuildEvent,
  CapabilityReport,
  CcSwitchProvidersResult,
  CcSwitchTemplatesResult,
  CcSwitchRequest,
  DiagnosticBundle,
  DiscoveryReport,
  DoctorReport,
  EnvReadiness,
  FetchModelsResult,
  ForgetResult,
  ForgetPreview,
  OpTrace,
  HistoryPatch,
  InstallerHandoff,
  LogsTail,
  OnboardingPatch,
  OnboardingState,
  PreflightReport,
  ProviderStatus,
  PtyEvent,
  RuntimeListResult,
  RuntimeServicesResult,
  RuntimeSnapshot,
  RuntimeConfig,
  RuntimeStartResult,
  LeaseClaimResult,
  ReconcilePayload,
  ShutdownRequest,
  SaveOutcome,
  SessionExit,
  SpoolPage,
  SessionSnapshot,
  SettingsDocument,
  SettingsPatch,
  ShutdownReport,
  SubscriptionStatus,
  UsageOverview,
  UsageRange,
  WorkbenchHistory,
} from "../types";

// --- S1.2: CLI discovery / pin / capability ---

export const negotiateCapabilities = () => invoke<CapabilityReport>("negotiate_capabilities");

export const cliDiscover = (explicitPath: string | null = null) =>
  invoke<DiscoveryReport>("cli_discover", { explicitPath });

export const cliClearPin = () => invoke<void>("cli_clear_pin");

export const cliPin = (path: string) => invoke<CapabilityReport>("cli_pin", { path });

// --- S1.3: session data plane ---

export const openSession = (
  runtimeId: string,
  sessionId: string,
  agent: string,
  workspace: string,
  onEvent: Channel<PtyEvent>,
  resumeConversationId?: string | null,
  forkSession = false,
  workingDirectory?: string,
) =>
  invoke<SessionSnapshot>("open_session", {
    runtimeId,
    sessionId,
    agent,
    workspace,
    onEvent,
    // v2.1.8 T4: provider conversation id for resume (None = normal open).
    resumeConversationId: resumeConversationId ?? null,
    // b8 R2: Claude-only fork resume (creates a new provider session).
    forkSession,
    ...(workingDirectory ? { workingDirectory } : {}),
  });

// --- v2.1.8 T4: agent conversation discovery (captured, no PTY) ---

export const liveSessionConversations = (workspace: string, runtimeId: string) =>
  invoke<{ sessions: {session_id: string; agent: string; conversation_id?: string | null; native_idle?: boolean; managed_codex?: boolean; legacy_openai?: boolean; state?: string}[] }>(
    "live_session_conversations", {workspace, runtimeId},
  );

export const conversationList = (workspace: string) =>
  invoke<import("../types").ConversationListResult>("conversation_list", {
    workspace,
  });

export const conversationImport = (workspace: string, agent: string, title: string) =>
  invoke<{ conversation_id: string; agent: string; title: string } | null>(
    "conversation_import",
    { workspace, agent, title },
  );

export const conversationPreflight = (
  workspace: string,
  conversationId: string,
  agent: string,
) =>
  invoke<import("../types").ConversationPreflightResult>("conversation_preflight", {
    workspace,
    conversationId,
    agent,
  });

export const conversationDelete = (
  workspace: string,
  conversationId: string,
  agent: string,
) =>
  invoke<import("../types").ConversationDeleteResult>("conversation_delete", {
    workspace,
    conversationId,
    agent,
  });

export const conversationRename = (
  workspace: string,
  conversationId: string,
  agent: string,
  title: string,
) =>
  invoke<import("../types").ConversationRenameResult>("conversation_rename", {
    workspace,
    conversationId,
    agent,
    title,
  });


// --- v2.1.15 b6: Work Record / Collection IPC ---

export const workRecordList = (workspace: string) =>
  invoke<import("../types").WorkRecordListResult>("work_record_list", { workspace });

export const workRecordCreate = (workspace: string, title: string) =>
  invoke<import("../types").WorkRecordCollectionResult>("work_record_create", {
    workspace,
    title,
  });

export const workRecordRename = (workspace: string, id: string, title: string) =>
  invoke<import("../types").WorkRecordCollectionResult>("work_record_rename", {
    workspace,
    id,
    title,
  });

export const workRecordActivate = (workspace: string, id: string) =>
  invoke<import("../types").WorkRecordActiveResult>("work_record_activate", { workspace, id });

export const workRecordDeactivate = (workspace: string) =>
  invoke<import("../types").WorkRecordActiveResult>("work_record_deactivate", { workspace });

export const workRecordArchive = (workspace: string, id: string) =>
  invoke<import("../types").WorkRecordCollectionResult>("work_record_archive", { workspace, id });

export const workRecordRestore = (workspace: string, id: string) =>
  invoke<import("../types").WorkRecordCollectionResult>("work_record_restore", { workspace, id });

export const workRecordAddMember = (
  workspace: string,
  id: string,
  agent: "claude" | "codex",
  conversationId: string,
  runtimeId?: string | null,
) =>
  invoke<import("../types").WorkRecordMemberResult>("work_record_add_member", {
    workspace,
    id,
    agent,
    conversationId,
    runtimeId: runtimeId ?? null,
  });

export const workRecordRemoveMember = (
  workspace: string,
  id: string,
  agent: "claude" | "codex",
  conversationId: string,
) =>
  invoke<import("../types").WorkRecordRemoveResult>("work_record_remove_member", {
    workspace,
    id,
    agent,
    conversationId,
  });

export const workRecordReorderCollections = (workspace: string, ids: string[]) =>
  invoke<import("../types").WorkRecordCollectionsResult>("work_record_reorder_collections", {
    workspace,
    ids,
  });

export const workRecordReorderMembers = (
  workspace: string,
  id: string,
  memberKeys: string[],
) =>
  invoke<import("../types").WorkRecordCollectionResult>("work_record_reorder_members", {
    workspace,
    id,
    memberKeys,
  });

export const workRecordReorderUnfiled = (workspace: string, memberKeys: string[]) =>
  invoke<import("../types").WorkRecordUnfiledResult>("work_record_reorder_unfiled", {
    workspace,
    memberKeys,
  });

export const workRecordMoveMember = (
  workspace: string,
  fromId: string,
  memberKey: string,
  toId?: string | null,
  destinationOrder?: string[],
) =>
  invoke<import("../types").WorkRecordMoveResult>("work_record_move_member", {
    workspace,
    fromId,
    memberKey,
    toId: toId ?? null,
    destinationOrder: destinationOrder ?? null,
  });

export const workRecordDelete = (workspace: string, id: string) =>
  invoke<import("../types").WorkRecordDeleteResult>("work_record_delete", { workspace, id });

export const workRecordReconcile = (workspace: string) =>
  invoke<import("../types").WorkRecordReconcileResult>("work_record_reconcile", { workspace });
// --- 批 2 聊天式 UI: read-only conversation stream (tail paging) ---

export const conversationCancel = (requestId: string) =>
  invoke<void>("conversation_cancel", { requestId });

export const conversationRead = (
  workspace: string,
  conversationId: string,
  agent: string,
  tail?: number,
  before?: number,
  cursor?: string,
  requestId?: string,
) =>
  invoke<import("../types").ConversationReadResult>("conversation_read", {
    workspace,
    conversationId,
    agent,
    tail: tail ?? null,
    before: before ?? null,
    cursor: cursor ?? null,
    requestId: requestId ?? null,
  });

export const conversationExportMarkdown = (workspace: string, conversationId: string, agent: string, title: string) =>
  invoke<string | null>("conversation_export_markdown", { workspace, conversationId, agent, title });

const pausedSessionInputs = new Set<string>();

/** Freeze input for just the PTYs being checked and reconnected. This also
 * covers paste and topic sends while the provider dialog is in another tab. */
export function pauseSessionInputs(ids: string[]): () => void {
  for (const id of ids) pausedSessionInputs.add(id);
  return () => {
    for (const id of ids) pausedSessionInputs.delete(id);
  };
}

export const writeSession = (sessionId: string, bytes: number[]) =>
  pausedSessionInputs.has(sessionId)
    ? Promise.reject(new Error("Session is reconnecting"))
    : invoke<void>("write_session", { sessionId, bytes });

export const resizeSession = (sessionId: string, cols: number, rows: number) =>
  invoke<void>("resize_session", { sessionId, cols, rows });

/** O2 (D-11): page earlier output back from the session's on-disk spool.
 * Reads the RAW byte range [offset, offset+limit); server caps the page. */
export const sessionReadSpool = (sessionId: string, offset: number, limit: number) =>
  invoke<SpoolPage>("session_read_spool", { sessionId, offset, limit });

export const closeSession = (sessionId: string) => invoke<SessionExit>("close_session", { sessionId });

/** Natural-exit ack (03 §3.3): idempotent, removes terminal registry entries. */
export const ackSessionExit = (sessionId: string) =>
  invoke<AckResult>("ack_session_exit", { sessionId });

/** Unified exit coordinator: bounded session close + force-reap + flush. */
/** W3: Rust-side hide — the direct win32 call (the webview-side hide IPC
 * no-ops while a close request is pending; G-07). */
export const hideWindow = () => invoke<void>("hide_window");

export const shutdownWorkbench = (stopRuntime: boolean = false) =>
  invoke<ShutdownReport>("shutdown_workbench", { stopRuntime });

// --- Step 3: typed settings (02 §三.4; conflict replay is Rust-side) ---

export const loadSettings = () => invoke<SettingsDocument>("load_settings");

export const saveSettings = (expectedRevision: number, patch: SettingsPatch) =>
  invoke<SaveOutcome>("save_settings", { expectedRevision, patch });

export const resetGuiSettings = (expectedRevision: number) =>
  invoke<SaveOutcome>("reset_gui_settings", { expectedRevision });

// --- PERF P8 (D-13): low-spec mode ---

export interface LowSpecStatus {
  totalRam: number | null;
  lowSpec: boolean;
  justEnabled: boolean;
}

export const lowSpecStatus = () =>
  invoke<LowSpecStatus>("low_spec_status");

/** Key-preserving `.wslconfig` merge (auto adds missing keys; force writes).
 *  Only writes the file — the caller owns the wsl --shutdown confirmation. */
export const wslconfigMerge = (memory: string, processors: number, force: boolean) =>
  invoke<boolean>("wslconfig_merge", { memory, processors, force });

/** Resolve the final locale (explicit > installer > system > zh-CN). */
export const resolveLocale = (language: string | null = null) =>
  invoke<string>("resolve_locale", { language });

// --- S1.4: runtime control ---

export const startRuntime = (
  workspace: string,
  runtimeId: string,
  image: string | null = null,
  network: RuntimeConfig["network"] | null = null,
  scope: string | null = null
) => invoke<RuntimeStartResult>("start_runtime", { workspace, runtimeId, image, network, scope });

export const stopRuntime = (workspace: string, runtimeId: string) =>
  invoke<RuntimeSnapshot>("stop_runtime", { workspace, runtimeId });

// --- S2.1.a: preflight / inspect / restart / cancel ---

export const runtimePreflight = (
  workspace: string,
  runtimeId: string,
  image: string | null = null,
  network: RuntimeConfig["network"] | null = null,
  scope: string | null = null
) =>
  invoke<PreflightReport>("runtime_preflight", {
    workspace,
    runtimeId,
    image,
    network,
    scope,
  });

export const runtimeInspect = (workspace: string, runtimeId: string) =>
  invoke<RuntimeSnapshot>("runtime_inspect", { workspace, runtimeId });

/** PERF P1: the poll tick's ONE invocation — snapshot + best-effort services
 *  (services is null when the server-side 3s deadline elapsed). */
export interface RuntimeStatusResult {
  snapshot: RuntimeSnapshot;
  services?: RuntimeServicesResult | null;
}

export const runtimeStatus = (workspace: string, runtimeId: string) =>
  invoke<RuntimeStatusResult>("runtime_status", { workspace, runtimeId });

/** PERF P6a: zero-spawn steady-state poll (raw engine pipe + registry file).
 *  Same RuntimeSnapshot shape minus web_access (the store's light apply
 *  preserves the last full observation's gateway fields). */
export const runtimePollLight = (workspace: string, runtimeId: string) =>
  invoke<RuntimeSnapshot>("runtime_poll_light", { workspace, runtimeId });

export const runtimeRestart = (workspace: string, runtimeId: string) =>
  invoke<RuntimeSnapshot>("runtime_restart", { workspace, runtimeId });

export const listRuntimes = (workspace: string, owner: string | null = null) =>
  invoke<RuntimeListResult>("list_runtimes", { workspace, owner });

export const removeRuntime = (workspace: string, runtimeId: string, force = false) =>
  invoke<RuntimeSnapshot>("remove_runtime", { workspace, runtimeId, force });

export const getProviderStatus = (workspace: string, runtimeId: string, agent: string) =>
  invoke<ProviderStatus>("get_provider_status", { workspace, runtimeId, agent });

// --- svc-4: runtime web services (aisc.runtime-services/v1) ---
// The frontend only ever passes ids; canonical URLs (and the OS open) are
// regenerated/validated backend-side — no arbitrary-URL opener exists.

export const runtimeServices = (workspace: string, runtimeId: string) =>
  invoke<RuntimeServicesResult>("runtime_services", { workspace, runtimeId });

/** Backend re-resolves, validates and opens the service URL; resolves with
 * the URL that was opened (for toasts), rejects with a WorkbenchError. */
export const openRuntimeServiceUrl = (workspace: string, runtimeId: string, port: number) =>
  invoke<string>("open_runtime_service_url", { workspace, runtimeId, port });

/** Same backend resolution as open, but WITHOUT opening the browser — the
 * Services panel's copy action. Remote workspaces get the tunnel-local URL. */
export const runtimeServiceUrl = (workspace: string, runtimeId: string, port: number) =>
  invoke<string>("runtime_service_url", { workspace, runtimeId, port });

// --- runtime-lifecycle-ux Stage 2: reconcile + lease supervisor ---
// The lease heartbeat lives Rust-side (D-RUNTIME-12); claim/release here
// only start/stop it. The backend rejects foreign classifications
// (protocol error), so the payload type is trustworthy past this seam.

export const runtimeReconcile = (workspace: string, instanceId?: string) =>
  invoke<ReconcilePayload>("runtime_reconcile", { workspace, instanceId: instanceId ?? null });

export const leaseClaim = (workspace: string) =>
  invoke<LeaseClaimResult>("lease_claim", { workspace });

export const leaseRelease = (workspace: string) =>
  invoke<boolean>("lease_release", { workspace });

export const leaseSupervisorInfo = () =>
  invoke<{ instance_id: string }>("lease_supervisor_info");

/** Structured shutdown (02 §4): sessions -> per-runtime cleanup honoring
 * retention -> lease release -> flush. The legacy shutdownWorkbench stays
 * until Stage 3 migrates every exit path onto this. */
export const shutdownWorkbenchV2 = (request: ShutdownRequest) =>
  invoke<ShutdownReport>("shutdown_workbench_v2", { request });

// --- Stage 8e: cc-switch provider data plane (aisc.cc-switch-provider/v1) ---
// The request document (with any API key) rides the CLI child's stdin via the
// Rust side — never argv, never persisted.

export const ccSwitchProviders = (
  workspace: string, runtimeId: string, agent: string, revealId?: string,
) =>
  invoke<CcSwitchProvidersResult>("cc_switch_providers",
    { workspace, runtimeId, agent, revealId: revealId ?? null });

/** D-6.8: the add-provider template manifest (adapter `templates` op). */
export const ccSwitchTemplates = (workspace: string, runtimeId: string, agent: string) =>
  invoke<CcSwitchTemplatesResult>("cc_switch_templates",
    { workspace, runtimeId, agent });

export interface ModelRoutingSettings {
  sync_pending?: boolean;
  sync_state?: "waiting_tabs" | "rolled_back" | "rollback_failed" | "failed";
  sync_detail?: string;
  retries_left?: number;
  mode: "routing" | "direct";
  active: boolean;
  providers: { id: string; name: string; models: string[]; current: boolean; enabled: boolean;
    official: boolean; queue_enabled: boolean; policy: "inherit" | "enabled" | "disabled" }[];
}
export const ccSwitchRouting = <T>(workspace: string, runtimeId: string, agent: string, request: object) =>
  invoke<T>("cc_switch_routing", { workspace, runtimeId, agent, request });

export const createCodexThread = (workspace: string, runtimeId: string, provider: string, context: string, directory?: string) =>
  invoke<{conversation_id: string}>("create_codex_thread", { workspace, runtimeId, request: { provider, context, directory } });

export const ccSwitchAdd = (
  workspace: string, runtimeId: string, agent: string, request: CcSwitchRequest,
) => invoke<CcSwitchProvidersResult>("cc_switch_add", { workspace, runtimeId, agent, request });

export const ccSwitchEdit = (
  workspace: string, runtimeId: string, agent: string, providerId: string,
  request: CcSwitchRequest,
) => invoke<CcSwitchProvidersResult>("cc_switch_edit", {
  workspace, runtimeId, agent, providerId, request,
});

export const ccSwitchSwitch = (workspace: string, runtimeId: string, agent: string, providerId: string) =>
  invoke<CcSwitchProvidersResult>("cc_switch_switch", { workspace, runtimeId, agent, providerId });

export const ccSwitchDelete = (workspace: string, runtimeId: string, agent: string, providerId: string) =>
  invoke<CcSwitchProvidersResult>("cc_switch_delete", { workspace, runtimeId, agent, providerId });

/** IDEA-5 (5c): remote model list for the mapping dropdown. Degrades to
 * `available=false` (with the upstream message) instead of an error. */
export const ccSwitchFetchModels = (
  workspace: string, runtimeId: string, agent: string,
  providerId: string | null, apiKey?: string, baseUrl?: string, templateId?: string,
) =>
  invoke<FetchModelsResult>("cc_switch_fetch_models", {
    workspace, runtimeId, agent,
    providerId: providerId || null,
    apiKey: apiKey || null,
    templateId: templateId || null,
    // 手测 r2#3: add-mode inline probe — the FORM's endpoint rides stdin
    // when no provider row exists yet.
    baseUrl: baseUrl || null,
  });

// --- 2.1.10 R4b: which machine the Workbench drives ---
export const targetGet = () =>
  invoke<import("../types").TargetInfo>("target_get");
export const targetSet = (name: string, workspace?: string | null) =>
  invoke<import("../types").TargetInfo>("target_set", { name, workspace: workspace ?? null });

/** v2.1.13 remote CLI pairing: soft version probe (the
 * serve_protocol hard gate is unchanged). verdict:
 * "behind" | "equal" | "ahead" | "unknown" (unparseable). */
export interface RemoteCliInfo {
  machine: string;
  remoteVersion: string;
  localVersion: string;
  verdict: string;
  serveProtocol: number;
  restricted?: string[];
}
export const remoteCliInfo = (machine: string) =>
  invoke<RemoteCliInfo>("remote_cli_info", { machine });
export const targetClear = (workspace?: string | null) =>
  invoke<import("../types").TargetInfo>("target_clear", { workspace: workspace ?? null });

// --- IDEA-2 (2d): subscription + usage data plane ---
// The subscription URL / content ride the CLI child's stdin on the Rust side
// (credentials never travel via argv, logs or disk).

export const networkSubscriptionImport = (url: string) =>
  invoke<SubscriptionStatus>("network_subscription_import", { url });

export const networkSubscriptionImportFile = (content: string) =>
  invoke<SubscriptionStatus>("network_subscription_import_file", { content });

export const networkSubscriptionRefresh = () =>
  invoke<SubscriptionStatus>("network_subscription_refresh");

export const networkSubscriptionClear = () =>
  invoke<{ configured: boolean }>("network_subscription_clear");

export const networkSubscriptionShow = () =>
  invoke<SubscriptionStatus>("network_subscription_show");

export const usageOverview = (range: UsageRange, workspace?: string) =>
  invoke<UsageOverview>("usage_overview", { range, workspace: workspace ?? null });

/** IDEA-3 (3b): keyed by runtime_id — concurrent workspace starts each cancel
 * only their own op (a no-op once the start settled). */
export const cancelRuntimeStart = (runtimeId: string) =>
  invoke<void>("cancel_runtime_start", { runtimeId });

// --- S2.1.b: build --events streaming ---

export const buildImage = (tag: string, onEvent: Channel<BuildEvent>) =>
  invoke<void>("build_image", { tag, onEvent });

export interface ImageRebuildCheck {
  tag: string;
  image_id: string;
  exists: boolean;
  containers: string[];
  running_containers: string[];
}
export const checkImageRebuild = (tag: string, expectedImageId?: string) =>
  invoke<ImageRebuildCheck>("check_image_rebuild", { tag, expectedImageId });
export const rebuildImage = (tag: string, expectedImageId: string, noCache: boolean,
  taskId: string, onEvent: Channel<BuildEvent>) =>
  invoke<void>("rebuild_image", { tag, expectedImageId, noCache, taskId, onEvent });

/** IDEA-3 (3b): keyed by the build tag. Returns whether an active op was
 *  found and cancelled (false = cancel missed — logged by the caller). */
export const cancelBuild = (tag: string) => invoke<boolean>("cancel_build", { tag });

// --- S4.1.b fix: start the Docker engine (Docker Desktop) ---

export const startDocker = () => invoke<void>("start_docker");
export const openDockerReset = () => invoke<void>("open_docker_reset");

// --- Stage 5 (A-ONB02): environment readiness (installed ≠ engine ready) ---

export const envReadiness = () => invoke<EnvReadiness>("env_readiness");

export const envPollEngine = (deadlineMs: number) =>
  invoke<EnvReadiness>("env_poll_engine", { deadlineMs });

// --- S2.4.a: history persistence (02 §九) ---

export const loadHistory = () => invoke<WorkbenchHistory>("load_history");

export const saveHistory = (expectedRevision: number, patch: HistoryPatch) =>
  invoke<number>("save_history", { expectedRevision, patch });

// --- v2.1.7 S2: workspace forget / record-only clear (⑦⑧) ---

export const workspaceForgetPreview = (path: string) =>
  invoke<ForgetPreview>("workspace_forget_preview", { path });

export const workspaceForget = (
  path: string,
  machineName: string | null | undefined,
  expectedHistoryRevision: number,
) =>
  invoke<ForgetResult>("workspace_forget", {
    path,
    machineName: machineName ?? null,
    expectedHistoryRevision,
  });

/** 2.1.11 P1-3: zip the workspace's lifecycle files (agent memories/
 * configs/state, minus the toolchain cache) to a user-chosen path.
 * Returns the number of files written. */
export const workspaceExportLifecycle = (path: string, dest: string) =>
  invoke<number>("workspace_export_lifecycle", { path, dest });

/** v2.1.13 (zip-restore): result of restoring an exported lifecycle zip as
 * a NEW workspace. workspaceKey names the data-root dir derived from the
 * TARGET path (hash contract); sourcePath/exportedAt are manifest
 * provenance (null for pre-manifest v0 zips). */
export interface WorkspaceImportResult {
  workspaceKey: string;
  files: number;
  skipped: number;
  sourcePath: string | null;
  exportedAt: number | null;
}

export const workspaceImportLifecycle = (zipPath: string, targetPath: string) =>
  invoke<WorkspaceImportResult>("workspace_import_lifecycle", {
    zipPath,
    targetPath,
  });

// --- v2.1.13 (changes-page): read-only git integration (local repos only;
// no stage/commit/discard — display-only SCM semantics per D-6). ---
export interface WorkspaceGitInfo {
  available: boolean;
  branch: string;
}

export interface WorkspaceGitStatusEntry {
  path: string;
  x: string;
  y: string;
  renameFrom?: string;
}

export interface WorkspaceGitDiff {
  unified: string;
  binary: boolean;
  truncated: boolean;
}

export const workspaceGitInfo = (workspace: string) =>
  invoke<WorkspaceGitInfo>("workspace_git_info", { workspace });

export const workspaceGitStatus = (workspace: string) =>
  invoke<WorkspaceGitStatusEntry[]>("workspace_git_status", { workspace });

export const workspaceGitDiff = (workspace: string, relativePath: string) =>
  invoke<WorkspaceGitDiff>("workspace_git_diff", { workspace, relativePath });

export const workspaceHistoryRemove = (
  path: string,
  machineName: string | null | undefined,
  expectedHistoryRevision: number,
) =>
  invoke<number>("workspace_history_remove", {
    path,
    machineName: machineName ?? null,
    expectedHistoryRevision,
  });

export const workspacePathExists = (path: string) =>
  invoke<boolean>("workspace_path_exists", { path });

/** F2-B: one page of the remote workspace picker's browse dialog — fs.list
 * over the pooled serve connection, pinned at the remote $HOME (the v1.3
 * ready banner's `home`); server-side containment applies on top. */
export interface RemoteDirEntry {
  name: string;
  isDir: boolean;
}
export interface RemoteRoot {
  name: string;
  path: string;
}
export interface RemoteBrowseResult {
  /** Absolute remote path this page describes (already normalized). */
  cwd: string;
  /** The navigation up-limit (`/` or one Windows drive root). */
  root: string;
  /** Optional remote home; only a starting convenience, never a containment pin. */
  home?: string | null;
  /** All navigation roots reported by the remote CLI. */
  roots?: RemoteRoot[];
  entries: RemoteDirEntry[];
}

export const remoteBrowse = (path?: string, includeHidden?: boolean) =>
  invoke<RemoteBrowseResult>(
    "remote_browse",
    {
      ...(path === undefined ? {} : { path }),
      ...(includeHidden ? { includeHidden } : {}),
    },
  );

/** S4: reveal the build log file (data-root paths only) in the OS file manager. */
export const workspaceRevealDataFile = (path: string) =>
  invoke<void>("workspace_reveal_data_file", { path });

/** D-11: open the per-workspace cc-switch management folder (sync SSOT). */
export const openCcSwitchFolder = (workspace: string) =>
  invoke<string>("open_cc_switch_folder", { workspace });

// --- Stage 5 (ONB-01): onboarding state (schema-versioned, no secrets) ---

export const onboardingLoad = () => invoke<OnboardingState>("onboarding_load");

export const onboardingUpdate = (patch: OnboardingPatch) =>
  invoke<OnboardingState>("onboarding_update", { patch });

// --- Stage 5 (A-INS01/A-ONB08): installer handoff (non-sensitive, D5-07) ---

export const installerHandoff = () => invoke<InstallerHandoff>("installer_handoff");

// --- G-10: window geometry save/restore (02 §A-G10) ---

export const captureWindowGeometry = () => invoke<boolean>("capture_window_geometry");

// --- G-13: one-click diagnosis (05 §六, Step 12) ---

export const runDoctor = () => invoke<DoctorReport>("run_doctor");

// --- O7 (D-11): docker disk & cache panel (settings card) ---

export interface CacheDfRow {
  kind: string;
  total_count: string;
  active: string;
  size: string;
  reclaimable: string;
}

export interface CacheUsage {
  dockerAvailable: boolean;
  rows: CacheDfRow[];
}

export interface CachePruneEntry {
  kind: string;
  exit_code: number;
  reclaimed: string;
  error?: string | null;
}

export interface CacheCleanupResult {
  prunes: CachePruneEntry[];
  warnings: string[];
  rows_after: CacheDfRow[];
}

export const cacheUsage = () => invoke<CacheUsage>("cache_usage");

/** Prune builder cache + dangling images (until-filtered; CLI owns safety). */
export const cacheCleanup = (minAgeHours: number) =>
  invoke<CacheCleanupResult>("cache_cleanup", { minAgeHours });

// --- b5 (2.1.16): extensions unified management (skills / MCP / plugins) ---
export interface ExtensionsItem {
  kind: string;
  id: string;
  name: string;
  description?: string;
    description_url?: string;
    description_status?: "available" | "empty";
  repo?: string;
  transport?: string;
  url?: string;
  command?: string;
  env_keys?: string[];
  auth_required?: boolean;
  auth_configured?: boolean;
  auth_claude_configured?: boolean;
  auth_codex_configured?: boolean;
  auth_env_var?: string;
  marketplace?: string;
  version?: string;
  directory?: string;
  installs?: string;
  source?: string;
  sources?: string[];
  conflict?: boolean;
  scope?: string;
  last_updated?: string;
  branch?: string;
  enabled?: boolean;
  created_at?: string;
  updated_at?: string;
  latest_version?: string;
  latest_git_commit_sha?: string;
  enabled_claude?: boolean;
  enabled_codex?: boolean;
}

export interface ExtensionModuleMember {
  kind: "skills" | "mcp" | "plugins";
  identity: string;
  name: string;
  source_url: string;
}
export interface ExtensionModuleDefinition {
  id: string;
  name: string;
  members: ExtensionModuleMember[];
}
export interface ExtensionModuleDocument {
  schema_version: number;
  revision: number;
  definitions: ExtensionModuleDefinition[];
  hidden_builtin_ids: string[];
  // D-17: set once built-ins have migrated into `definitions` (persisted).
  builtin_seed_version?: number;
}
export const loadExtensionModules = () => invoke<ExtensionModuleDocument>("load_extension_modules");
export const saveExtensionModules = (expectedRevision: number, document: ExtensionModuleDocument) =>
  invoke<ExtensionModuleDocument>("save_extension_modules", { expectedRevision, document });

export interface ExtensionsCallParams {
  workspace: string;
  runtimeId: string;
  op: string;
  kind?: string;
  id?: string;
  agent?: string;
  on?: boolean;
  spec?: string;
  apps?: string;
  config?: string;
  query?: string;
  url?: string;
  specs?: string[];
}

export const extensionsCall = (p: ExtensionsCallParams) =>
  invoke<Record<string, unknown>>("extensions_call", {
    workspace: p.workspace,
    runtimeId: p.runtimeId,
    op: p.op,
    kind: p.kind ?? null,
    id: p.id ?? null,
    agent: p.agent ?? null,
    on: p.on ?? null,
    spec: p.spec ?? null,
    apps: p.apps ?? null,
    config: p.config ?? null,
    query: p.query ?? null,
    url: p.url ?? null,
    ...(p.specs ? { specs: p.specs } : {}),
  });
// --- v2.1.13 (docker-scan-fidelity): read-only per-item inspection ---
export interface CacheInspectRow {
  id: string;
  name: string;
  image?: string;
  state?: string;
  kind?: string;
  size?: string;
  unique_size?: string;
  shared?: boolean;
  dangling?: boolean;
  in_use?: boolean;
  size_bytes?: number | null;
  reclaimable_bytes?: number | null;
  will_be_cleaned?: boolean;
  last_used_at?: string;
  usage_count?: unknown;
  [key: string]: unknown;
}

export interface CacheInspectCategory {
  rows: CacheInspectRow[];
  summary: { count: number; reclaimable_bytes: number; unknown_count: number };
}

export interface CacheInspectReport {
  dockerAvailable: boolean;
  categories: Record<
    string,
    CacheInspectCategory | undefined
  >;
  capabilities: Record<string, unknown> | null;
  warnings: string[];
  disclaimer: string;
}

export const cacheInspect = () =>
  invoke<CacheInspectReport>("cache_inspect");

// --- v2.1.13 D-12: owned-resource management (container start/stop/rm,
// image rm/retag). The CLI re-verifies ownership in-lock and refuses
// anything not owned/legacy_owned with AISC_ERR_OWNERSHIP_REFUSED. ---
export interface ManagementResult {
  action: string;
  warnings: string[];
}

export const containerAction = (name: string, action: string) =>
  invoke<ManagementResult>("container_action", { name, action });

export const imageRm = (id: string) =>
  invoke<ManagementResult>("image_rm", { id });

export const imageTag = (id: string, repository: string, tag: string, oldRef?: string) =>
  invoke<ManagementResult>("image_tag", { id, repository, tag, ...(oldRef ? { oldRef } : {}) });

// --- B3 (2.1.12): docker resource admin (maintenance scan/cleanup/rebuild) ---

/** One classified container/image row (aisc.docker-scan/v1 projection). */
export interface DockerResource {
  id: string;
  name: string;
  image: string;
  status: string;
  tag: string;
  ownership: string;
  reason: string;
  state?: string;
}

export interface ScanBuckets {
  owned: DockerResource[];
  legacy_owned: DockerResource[];
  unverified: DockerResource[];
}

export interface DockerScanReport {
  dockerAvailable: boolean;
  dockerReason: string;
  containers: ScanBuckets;
  images: ScanBuckets;
  danglingOwned: DockerResource[];
  warnings: string[];
}

export interface CleanupOutcome {
  removed: string[];
  not_found: string[];
  failed: string[];
}

export interface DockerCleanupReport {
  containers: CleanupOutcome;
  images: CleanupOutcome;
  skippedUnverified: string[];
  warnings: string[];
}

/** Build failure preserves the old image (failed=true is reportable, not fatal). */
export interface DockerRebuildResult {
  tag: string;
  newImageId: string;
  imageChanged: boolean;
  oldImageAction: string;
  failed: boolean;
  warnings: string[];
  buildLogTail: string;
}

/** Read-only ownership classification (preview before any cleanup). */
export const dockerScan = (context: string) =>
  invoke<DockerScanReport>("docker_scan", { context });

/** Remove owned/legacy containers+images (CLI owns ordering + lock). */
export const dockerCleanup = (context: string) =>
  invoke<DockerCleanupReport>("docker_cleanup", { context });

/** No-cache rebuild from the LOCAL bundle root (local machine only). */
export const dockerRebuild = () => invoke<DockerRebuildResult>("docker_rebuild");

// --- Stage 6 (REL-01): op-trace ring + redacted diagnostic bundle ---

export const opTraces = () => invoke<OpTrace[]>("op_traces");
export const diagnosticBundle = (writePath?: string) =>
  invoke<DiagnosticBundle>("diagnostic_bundle", { writePath: writePath ?? null });

/** lifecycle-logging (P3): recent tail of the shared JSONL timeline. */
export const logsTail = (lines = 100) =>
  invoke<LogsTail>("logs_tail", { lines });

/** lifecycle-logging (P4.5): one frontend user action onto the shared
 * timeline. Fire-and-forget — logging never blocks or fails a UI action. */
export const logUiEvent = async (
  action: string,
  outcome: "ok" | "error",
  errorCode?: string,
): Promise<void> => {
  try {
    await invoke("log_ui_event", { action, outcome, errorCode: errorCode ?? null });
  } catch {
    /* best-effort by contract */
  }
};

// --- G-16: tray availability (03 §A-G16-4, Step 15) ---

export const trayAvailable = () => invoke<boolean>("tray_available");

/** Hide the tray icon immediately after the exit confirm passes (the window
 * already hides instantly; cleanup continues in the background). */
export const trayRemove = () => invoke<void>("tray_remove");

// --- Stage 3 (3c): Workspace Explorer + Agent Artifacts ---

export const artifactList = (kind: string | null = null, cursor: number | null = null) =>
  invoke<import("../types").ArtifactListResult>("artifact_list", { kind, cursor });

export const artifactInspect = (artifactId: string) =>
  invoke<import("../types").ArtifactInspectResult>("artifact_inspect", { artifactId });

export const artifactRefresh = (workspace: string) =>
  invoke<unknown>("artifact_refresh", { workspace });

export const workspaceList = (
  workspace: string,
  relativeDir: string,
  cursor: string | null = null,
  includeIgnored = false,
) =>
  invoke<import("../types").WorkspaceListResult>("workspace_list", {
    workspace,
    relativeDir,
    cursor: cursor ? Number(cursor) : null,
    includeIgnored,
  });

export const workspaceOpen = (workspace: string, relativePath: string) =>
  invoke<void>("workspace_open", { workspace, relativePath });

export const workspaceReadImage = (workspace: string, relativePath: string) =>
  invoke<string>("workspace_read_image", { workspace, relativePath });

export const recordWebImage = (url: string) => invoke<string>("record_web_image", { url });

export const workspaceReveal = (workspace: string, relativePath: string) =>
  invoke<void>("workspace_reveal", { workspace, relativePath });

export const workspaceCopyPath = (workspace: string, relativePath: string) =>
  invoke<import("../types").WorkspaceCopyResult>("workspace_copy_path", {
    workspace,
    relativePath,
  });

// --- Stage 11 (11b): contained Explorer mutations -----------------------------
// Only workspace-relative paths + a single basename cross the IPC boundary;
// containment and basename validation are re-done in Rust (D11-04).

/** v2.1.13 (image-drag): upload one OS image into `<workspace>/.aisc/uploads/`
 * (contained, no-clobber, atomic; 20 MiB cap). Returns the mutation result
 * whose relative_path is the uploaded workspace-relative path. */
export const workspaceUploadImage = (
  workspace: string,
  name: string,
  bytesBase64: string,
) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_upload_image", {
    workspace,
    name,
    bytesBase64,
  });

export const workspaceCreateFile = (workspace: string, relativeDir: string, name: string) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_create_file", {
    workspace,
    relativeDir,
    name,
  });

export const workspaceCreateDir = (workspace: string, relativeDir: string, name: string) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_create_dir", {
    workspace,
    relativeDir,
    name,
  });

export const workspaceCopyEntriesToSystemClipboard = (
  workspace: string,
  sourceRelativePaths: string[],
) =>
  invoke<import("../types").WorkspaceClipboardResult>("workspace_copy_entries_to_system_clipboard", {
    workspace,
    sourceRelativePaths,
  });

export const workspacePasteSystemClipboard = (
  workspace: string,
  destinationRelativeDir: string,
) =>
  invoke<import("../types").WorkspaceBatchResult>("workspace_paste_system_clipboard", {
    workspace,
    destinationRelativeDir,
  });

export const workspaceDeleteEntry = (workspace: string, relativePath: string) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_delete_entry", {
    workspace,
    relativePath,
  });

export const workspacePasteEntries = (
  workspace: string,
  sourceRelativePaths: string[],
  destinationRelativeDir: string,
) =>
  invoke<import("../types").WorkspaceBatchResult>("workspace_paste_entries", {
    workspace,
    sourceRelativePaths,
    destinationRelativeDir,
  });

export const workspaceCopyEntry = (
  workspace: string,
  sourceRelativePath: string,
  destinationRelativeDir: string,
) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_copy_entry", {
    workspace,
    sourceRelativePath,
    destinationRelativeDir,
  });

export const workspaceRename = (workspace: string, relativePath: string, newName: string) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_rename", {
    workspace,
    relativePath,
    newName,
  });

export const workspaceMove = (workspace: string, relativePath: string, destinationDir: string) =>
  invoke<import("../types").WorkspaceMutationResult>("workspace_move", { workspace, relativePath, destinationDir });

export type ProxyGroups = Record<string, { current: string; nodes: string[]; selectable?: boolean }>;
export type ProxyAction = "list" | "select" | "delay" | "delay-all" | "mode" | "tun" | "system-proxy" | "probe";
export type OutboundMode = "rule" | "global" | "direct";
export type ProxyNodesResult = {
  groups?: ProxyGroups;
  delay?: number;
  group?: string;
  delays?: Record<string, number | null>;
  mode?: OutboundMode;
  tun?: boolean;
  system_proxy?: boolean;
  /** D-25: mixed-port connectivity probe result. */
  connected?: boolean;
  status?: number | null;
  target?: string;
};
export const proxyNodes = (
  workspace: string,
  runtimeId: string,
  action: ProxyAction,
  group = "",
  node = "",
  value = "",
) =>
  invoke<ProxyNodesResult>("proxy_nodes", { workspace, runtimeId, action, group, node, value });

// --- Stage 3 (3d): workspace watcher ---

export const workspaceWatchStart = (workspace: string) =>
  invoke<void>("workspace_watch_start", { workspace });

export const workspaceWatchStop = () => invoke<void>("workspace_watch_stop");

export const workspaceRescan = (workspace: string) =>
  invoke<void>("workspace_rescan", { workspace });

// --- A7 (0.1.0, D-8 自研): Workbench self-update ---

export interface UpdateInfo {
  current: string;
  latest: string | null;
  updateAvailable: boolean;
  setupUrl: string | null;
  sha256Url: string | null;
  releaseUrl: string | null;
  cliCurrent?: string | null;
  cliLatest?: string | null;
  cliUpdateAvailable?: boolean;
  note: string;
}

export interface UpdateDownloadResult {
  path: string;
  sha256: string;
  size: number;
}

export const checkHostProxyResources = () => invoke<string>("check_host_proxy_resources");
export interface HostProxyStatus {
  impact?: { revision: string; workspaces: string[] } | null;
  recovery?: Array<{
    scope: string;
    cause: "core" | "port" | "authentication" | "identity";
    attempt: number;
    exhausted: boolean;
  }>;
  phase: "disabled" | "starting" | "ready" | "blocked" | "stopping";
  generation: number;
  version: string | null;
  reason: string | null;
}
export const hostProxyStatus = () => invoke<HostProxyStatus>("host_proxy_status");
export const enableHostProxy = () => invoke<HostProxyStatus>("enable_host_proxy");
export const disableHostProxy = (revision?: string) => invoke<HostProxyStatus>("disable_host_proxy", { revision });
export const appCheckUpdate = () => invoke<UpdateInfo>("app_check_update");

/** Progress events ride the `update://progress` Tauri event. */
export const appDownloadUpdate = (setupUrl: string, sha256Url: string, targetVersion: string, requestId?: string) =>
  invoke<UpdateDownloadResult>("app_download_update", { setupUrl, sha256Url, targetVersion, requestId });

/** Selects the verified installer in Explorer, opens it normally, then exits. */
export const appInstallUpdate = (setupPath: string) =>
  invoke<void>("app_install_update", { setupPath });

// Topic workshop: target-aware CLI data plane, no model calls in the UI.
export type TopicAction = "continue" | "feedback" | "guide" | "improve";
export interface TopicSummary {
  id: string;
  title: string;
  relative_path: string;
  skill_version: string;
  created_at: string;
}
export interface TopicRequest {
  id: string;
  action: TopicAction;
  relative_path: string;
  prompt: string;
  created_at: string;
}
export interface TopicEvent {
  id: string;
  type: string;
  summary: string;
  recorded_at?: string;
  data: Record<string, unknown>;
}
export interface TopicDetail extends TopicSummary {
  iteration_log?: string;
  internal_files?: string[];
  guide: string;
  state: string;
  events: TopicEvent[];
  files: string[];
  requests: TopicRequest[];
  warnings: string[];
}
export interface TopicCheck {
  status: string;
  checked_events: number;
  errors: string[];
  warnings: string[];
  scope: string;
}
export interface TopicCallParams {
  workspace: string;
  operation: "list" | "create" | "show" | "prepare" | "check" | "activate" | "deactivate" | "sync" | "personal-list" | "personal-save" | "bind-session" | "session-action";
  id?: string;
  title?: string;
  text?: string;
  sources?: string[];
  action?: TopicAction | "stop" | "retry";
  personal?: PersonalCapabilityDraft;
  sessionId?: string;
  agent?: "claude" | "codex";
}
export interface PersonalTemplate { id: string; name: string; description: string; rules: string; skill: string }
export interface PersonalRevision {
  revision: number; name: string; rules: string; skill: string; reason: string;
  verification: string; enabled: boolean; created_at: string;
}
export interface PersonalProfile { id: string; template_id: string; history: PersonalRevision[] }
export interface PersonalCapabilityDraft {
  id: string; template_id: string; expected_revision: number; name: string;
  rules: string; skill: string; reason: string; verification: string; enabled: boolean;
}
export const topicCall = <T = Record<string, unknown>>(params: TopicCallParams) =>
  invoke<T>("topic_call", params as unknown as Record<string, unknown>);
export interface UpdateHealthObservation {
  scope: string;
  endpoint: string;
  route: "direct" | "mirror";
  transport: "direct" | "system-proxy" | "host-proxy";
  status: string;
  latencyMs: number;
  errorCode: string | null;
  checkedAt: number;
}
export interface UpdateHealth {
  workbenchVersion: string;
  observations: UpdateHealthObservation[];
  containerExtensions: { status: string; reason: string };
}
export const appUpdateHealth = () => invoke<UpdateHealth>("app_update_health");
