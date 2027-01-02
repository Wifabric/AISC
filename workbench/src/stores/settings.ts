/**
 * Typed settings store (Step 3, 02 §三.4).
 *
 * The backend is the single source of truth: defaults live in Rust, unknown
 * fields survive round-trips, invalid fields fall back per-field with issues.
 * The store holds the loaded document, a last-saved snapshot for the dirty
 * indicator (A-G01-5: in-memory values are never conflated with what is on
 * disk), and save/reset with backend-side conflict replay.
 */
import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as ipc from "../lib/ipc";
import { applyLocale, i18n } from "../i18n";
import { useToastStore } from "./toast";
import { useWorkspacesStore } from "./workspaces";
import type { SaveOutcome, SettingsDocument, SettingsPatch, TargetInfo } from "../types";

export type SaveState = "idle" | "saving" | "saved" | "error";

function cloneDoc(d: SettingsDocument): SettingsDocument {
  return JSON.parse(JSON.stringify(d)) as SettingsDocument;
}

function errorText(e: unknown): string {
  const err = e as { message?: string; technical_detail?: string };
  const message = err?.message ?? String(e);
  const detail = err?.technical_detail;
  if (!detail || detail === message) return message;
  return `${message}：${detail}`;
}

export const useSettingsStore = defineStore("settings", () => {
  const doc = ref<SettingsDocument | null>(null);
  /** Last known disk state (after load/save/reset). `dirty` compares against it. */
  const lastSaved = ref<SettingsDocument | null>(null);
  const saveState = ref<SaveState>("idle");
  // --- 2.1.10 R4b: the drive target (F-A01: components reach this only
  // through this store, never lib/ipc directly). Refreshed once at store
  // creation; switching rides target_set/target_clear.
  const targetRef = ref<TargetInfo | null>(null);
  const targetError = ref<string | null>(null);

  // --- v2.1.13 remote CLI pairing: per-machine soft version probe ---
  // The serve_protocol hard gate is separate and untouched; this is the
  // "needs update" hint layer (remote-cli-pairing.md).
  const remoteVersions = ref<Record<string, ipc.RemoteCliInfo>>({});
  const versionBusy = ref<Record<string, boolean>>({});
  const lastToasted = ref<Record<string, true>>({});
  function maybeToastBehind(machine: string, info: ipc.RemoteCliInfo): void {
    if (info.verdict !== "behind") return;
    const key = `${machine}:${info.remoteVersion}`;
    if (lastToasted.value[key]) return; // once per machine+version
    lastToasted.value = { ...lastToasted.value, [key]: true };
    const toast = useToastStore();
    toast.push(
      i18n.global.t("settings.machines.behindToast", {
        machine,
        remote: info.remoteVersion || "?",
        local: info.localVersion || "?",
      }),
      {
        kind: "info",
        action: {
          label: i18n.global.t("settings.machines.behindToastAction"),
          run: () => void useWorkspacesStore().openSettingsTab(),
        },
      },
    );
  }
  async function checkRemoteCliVersion(machine: string): Promise<void> {
    if (versionBusy.value[machine]) return;
    versionBusy.value = { ...versionBusy.value, [machine]: true };
    try {
      const info = await ipc.remoteCliInfo(machine);
      remoteVersions.value = { ...remoteVersions.value, [machine]: info };
      maybeToastBehind(machine, info);
    } catch {
      // soft hint: a failed probe degrades to "unknown" — never a blocker
      remoteVersions.value = {
        ...remoteVersions.value,
        [machine]: {
          machine, remoteVersion: "", localVersion: "",
          verdict: "unknown", serveProtocol: 0,
        },
      };
    } finally {
      versionBusy.value = { ...versionBusy.value, [machine]: false };
    }
  }
  void (async () => {
    try {
      targetRef.value = await ipc.targetGet();
    } catch { /* surfaced on demand via switchTarget */ }
  })();

  const error = ref<string | null>(null);

  const loaded = computed(() => doc.value !== null);
  const readOnly = computed(() => doc.value?.readOnly ?? false);
  const corrupted = computed(() => doc.value?.corrupted ?? false);

  /** Any GUI field differs from the last saved/loaded disk state. */
  const dirty = computed(() => {
    if (!doc.value || !lastSaved.value) return false;
    return (
      JSON.stringify(doc.value.ui) !== JSON.stringify(lastSaved.value.ui) ||
      JSON.stringify(doc.value.terminal) !== JSON.stringify(lastSaved.value.terminal) ||
      JSON.stringify(doc.value.window) !== JSON.stringify(lastSaved.value.window) ||
      JSON.stringify(doc.value.hostTools ?? []) !==
        JSON.stringify(lastSaved.value.hostTools ?? []) ||
      JSON.stringify(doc.value.remoteMachines ?? []) !==
        JSON.stringify(lastSaved.value.remoteMachines ?? []) ||
      JSON.stringify(doc.value.performance) !== JSON.stringify(lastSaved.value.performance)
    );
  });

  function applyDoc(d: SettingsDocument): void {
    doc.value = cloneDoc(d);
    lastSaved.value = cloneDoc(d);
    saveState.value = "idle";
    error.value = null;
  }

  async function load(): Promise<void> {
    try {
      applyDoc(await ipc.loadSettings());
    } catch (e) {
      error.value = (e as { message?: string })?.message ?? String(e);
      saveState.value = "error";
    }
  }

  /** Apply GUI edits to the working copy (not persisted until save()). */
  function patch(p: SettingsPatch): void {
    if (!doc.value) return;
    if (p.ui) doc.value.ui = { ...doc.value.ui, ...p.ui };
    if (p.terminal) doc.value.terminal = { ...doc.value.terminal, ...p.terminal };
    if (p.window) doc.value.window = { ...doc.value.window, ...p.window };
  }

  /** Discard unsaved edits and return to the last saved/loaded state. */
  function cancel(): void {
    if (lastSaved.value) doc.value = cloneDoc(lastSaved.value);
    saveState.value = "idle";
    error.value = null;
  }

  /** G-09: language is immediate-effect - re-resolve the locale after a
   * persisted language change (explicit value wins; auto re-runs the chain). */
  async function applyLanguage(): Promise<void> {
    applyLocale(await ipc.resolveLocale(doc.value?.ui.language ?? "auto"));
  }

  async function save(): Promise<SaveOutcome | null> {
    if (!doc.value || saveState.value === "saving") return null;
    saveState.value = "saving";
    error.value = null;
    try {
      const outcome = await ipc.saveSettings(doc.value.revision, {
        ui: doc.value.ui,
        terminal: doc.value.terminal,
        window: doc.value.window,
        hostTools: doc.value.hostTools ?? [],
        remoteMachines: doc.value.remoteMachines ?? [],
        ...(doc.value.performance ? { performance: doc.value.performance } : {}),
      });
      doc.value.revision = outcome.revision;
      doc.value.issues = outcome.issues;
      lastSaved.value = cloneDoc(doc.value);
      saveState.value = "saved";
      await applyLanguage();
      void ipc.logUiEvent?.("settings_save", "ok");
      return outcome;
    } catch (e) {
      error.value = (e as { message?: string })?.message ?? String(e);
      saveState.value = "error";
      void ipc.logUiEvent?.("settings_save", "error",
        (e as { code?: string })?.code ?? undefined);
      return null;
    }
  }

  /** Reset GUI fields to defaults; aisc_cli_path/history/Runtime untouched.
   * Reloads from the backend so defaults never live in the frontend. */
  async function reset(): Promise<SaveOutcome | null> {
    if (!doc.value || saveState.value === "saving") return null;
    saveState.value = "saving";
    error.value = null;
    try {
      const outcome = await ipc.resetGuiSettings(doc.value.revision);
      applyDoc(await ipc.loadSettings());
      await applyLanguage(); // language back to auto -> re-resolve
      return outcome;
    } catch (e) {
      error.value = (e as { message?: string })?.message ?? String(e);
      saveState.value = "error";
      return null;
    }
  }

  // --- O7 (D-11): docker disk & cache panel (settings card) ---
  const cacheUsage = ref<import("../lib/ipc").CacheUsage | null>(null);
  const cacheBusy = ref(false);
  const cacheError = ref<string | null>(null);
  const cacheLog = ref<string[]>([]);

  async function loadCacheUsage(): Promise<void> {
    cacheBusy.value = true;
    cacheError.value = null;
    try {
      cacheUsage.value = await ipc.cacheUsage();
    } catch (e) {
      cacheError.value = errorText(e);
    } finally {
      cacheBusy.value = false;
    }
  }


  // --- B3 (2.1.12): docker resource admin (scan preview -> confirm -> act) ---
  const dockerReport = ref<import("../lib/ipc").DockerScanReport | null>(null);
  const dockerBusy = ref(false);
  const dockerRebuilding = ref(false);
  const dockerError = ref<string | null>(null);
  const dockerLog = ref<string[]>([]);

  function dockerLogLine(line: string): void {
    dockerLog.value.push(line);
    if (dockerLog.value.length > 20) dockerLog.value.splice(0, dockerLog.value.length - 20);
  }

  /** Read-only classification pass (upgrade context = the conservative
   * default the CLI itself uses for evidence rules). */
  async function loadDockerScan(): Promise<void> {
    dockerBusy.value = true;
    dockerError.value = null;
    try {
      dockerReport.value = await ipc.dockerScan("upgrade");
      for (const w of dockerReport.value.warnings) dockerLogLine(`⚠ ${w}`);
    } catch (e) {
      dockerError.value = errorText(e);
    } finally {
      dockerBusy.value = false;
    }
  }

  /** b16: one Docker data plane — ownership scan plus itemized inspect. */
  type CachePrune = { kind: string; reclaimed?: string; error?: string | null };
  type CacheCleanup = { prunes: CachePrune[]; warnings: string[] };

  /** v2.1.16 preview b1: Docker cleanup output is one actionable result line. */
  function cacheCleanupText(cache: CacheCleanup): string {
    const cachePrunes = cache.prunes.filter((p) => p.kind === "builder" || p.kind === "dangling");
    const failed = cache.prunes.filter((p) => p.error).length;
    const reclaimed = [...cachePrunes]
      .reverse()
      .map((p) => {
        const total = /Total reclaimed space:\s*(.+)/.exec(p.reclaimed ?? "")?.[1]?.trim();
        return total ?? p.reclaimed?.trim();
      })
      .find((value) => value && value !== "0B" && value !== "0 B");
    const nodeRemoved = cache.prunes.some((p) =>
      p.kind === "node-image" && !p.error && /Untagged:/.test(p.reclaimed ?? ""));
    const parts = [
      reclaimed ? `回收 ${reclaimed}` : "无可回收空间",
      failed ? `失败 ${failed}` : "",
      nodeRemoved ? "Node 基础镜像标签已移除" : "",
      cache.warnings.length ? `警告 ${cache.warnings.length}` : "",
    ].filter(Boolean);
    return parts.join("，");
  }
  async function refreshDockerResources(): Promise<void> {
    const [scan, inspect] = await Promise.all([
      ipc.dockerScan("upgrade"),
      ipc.cacheInspect(),
    ]);
    dockerReport.value = scan;
    inspectReport.value = inspect;
    // Preview b1: warnings stay on the cards/diagnostics instead of flooding
    // the operation log after every cleanup refresh.
  }

  async function scanDockerResources(): Promise<void> {
    dockerBusy.value = true;
    dockerError.value = null;
    try {
      await refreshDockerResources();
    } catch (e) {
      dockerError.value = errorText(e);
    } finally {
      dockerBusy.value = false;
    }
  }

  /** Full clean (uninstall context: containers + images). The scan preview
   * rides the card above; the CLI re-scans under the maintenance lock
   * anyway (invariant: never trust a stale list). */
  async function runDockerCleanup(): Promise<void> {
    dockerBusy.value = true;
    dockerError.value = null;
    dockerLog.value = [];
    try {
      const r = await ipc.dockerCleanup("uninstall");
      const cache = await ipc.cacheCleanup(24);
      const failed = r.containers.failed.length + r.images.failed.length;
      const parts = [
        `容器 ${r.containers.removed.length}`,
        `镜像 ${r.images.removed.length}`,
        failed ? `失败 ${failed}` : "",
        cacheCleanupText(cache),
      ].filter(Boolean);
      dockerLogLine(`清理完成：${parts.join("，")}`);
      await refreshDockerResources();
    } catch (e) {
      dockerError.value = errorText(e);
    } finally {
      dockerBusy.value = false;
    }
  }

  /** b3 (2.1.16 反馈 #9): dedicated build-cache cleanup — builder + dangling
   * prune only (CLI owns the 24h safety filter); containers/images untouched.
   * Refreshes the unified scan so pre/post numbers are always current. */
  async function runCacheCleanup(): Promise<void> {
    dockerBusy.value = true;
    dockerError.value = null;
    dockerLog.value = [];
    try {
      const cache = await ipc.cacheCleanup(24);
      dockerLogLine(`清理完成：${cacheCleanupText(cache)}`);
      await refreshDockerResources();
    } catch (e) {
      dockerError.value = errorText(e);
    } finally {
      dockerBusy.value = false;
    }
  }

  /** No-cache rebuild from the LOCAL bundle root (long op, 30+ min budget). */
  async function runDockerRebuild(): Promise<void> {
    dockerRebuilding.value = true;
    dockerError.value = null;
    try {
      const r = await ipc.dockerRebuild();
      if (r.failed) {
        dockerError.value = `重建失败（旧镜像已保留）${r.buildLogTail ? "：" + r.buildLogTail : ""}`;
      } else {
        dockerLogLine(`镜像已重建: ${r.tag} → ${r.newImageId.slice(0, 19)}（旧镜像 ${r.oldImageAction}）`);
      }
      for (const w of r.warnings) dockerLogLine(`⚠ ${w}`);
    } catch (e) {
      dockerError.value = errorText(e);
    } finally {
      dockerRebuilding.value = false;
    }
  }

  // --- v2.1.13 (docker-scan-fidelity): read-only per-item inspection ---
  // Manual only (D-2): nothing here ever runs on a timer or hooks a build;
  // the user presses the button, the CLI collects ls/df/du, nothing more.
  // --- v2.1.13 D-12: owned-resource management (settings 路由, F-A01) ---
  const managementBusy = ref<string | null>(null);
  async function runManagement(
    kind: "container" | "image",
    fn: () => Promise<ipc.ManagementResult>,
  ): Promise<string | null> {
    if (managementBusy.value) return "busy";
    managementBusy.value = kind;
    const targetKey = JSON.stringify(targetRef.value);
    try {
      const result = await fn();
      if (JSON.stringify(targetRef.value) !== targetKey) return "target changed";
      const warnings = result?.warnings ?? [];
      if (!warnings.length) dockerLogLine(i18n.global.t("settings.docker.manage.done"));
      for (const warning of warnings) dockerLogLine(`⚠ ${warning}`);
      await loadDockerScan(); // re-scan refreshes rows (删前必重扫的 UI 面)
      return warnings.length ? warnings.join("; ") : null;
    } catch (e) {
      const msg = errorText(e);
      if (JSON.stringify(targetRef.value) === targetKey) dockerLogLine(`\u26a0 ${msg}`);
      return msg;
    } finally {
      managementBusy.value = null;
    }
  }
  const containerAction = (name: string, action: string) =>
    runManagement("container", () => ipc.containerAction(name, action));
  const imageRm = (id: string) =>
    runManagement("image", () => ipc.imageRm(id));
  const imageTag = (id: string, repository: string, tag: string, oldRef?: string) =>
    runManagement("image", () => ipc.imageTag(id, repository, tag, oldRef));
  const inspectReport = ref<ipc.CacheInspectReport | null>(null);
  const inspectBusy = ref(false);
  const inspectError = ref<string | null>(null);
  async function loadDockerInspect(): Promise<void> {
    if (inspectBusy.value) return;
    inspectBusy.value = true;
    inspectError.value = null;
    try {
      const report = await ipc.cacheInspect();
      if (!report.dockerAvailable) {
        // D-9b hand-test: a docker-off click used to render silent empty
        // groups - surface an explicit warning instead.
        inspectError.value = i18n.global.t("settings.disk.inspect.dockerOff");
        return;
      }
      inspectReport.value = report;
    } catch (e) {
      inspectError.value = errorText(e);
    } finally {
      inspectBusy.value = false;
    }
  }

  return {
    doc,
    // --- R4b: the drive target ---
    target: computed((): TargetInfo | null => targetRef.value),
    targetError,
    // --- v2.1.13 remote CLI pairing ---
    remoteVersions,
    versionBusy,
    checkRemoteCliVersion,
    // --- v2.1.13 docker-scan-fidelity ---
    inspectReport,
    inspectBusy,
    inspectError,
    loadDockerInspect,
    managementBusy,
    containerAction,
    imageRm,
    imageTag,
    async refreshTarget(): Promise<void> {
      try {
        targetRef.value = await ipc.targetGet();
        targetError.value = null;
      } catch (e) {
        targetError.value = (e as { message?: string })?.message || String(e);
      }
    },
    async switchTarget(name: string | null, workspace?: string | null): Promise<void> {
      const activeWorkspace = (workspace ?? useWorkspacesStore().activeRuntime.workspace.value.trim()) || null;
      try {
        targetRef.value = name
          ? await ipc.targetSet(name, activeWorkspace)
          : await ipc.targetClear(activeWorkspace);
        useWorkspacesStore().setDriveMachine(targetRef.value?.machine?.name ?? null);
        targetError.value = null;
      } catch (e) {
        targetError.value = (e as { message?: string; technical_detail?: string })
          ?.technical_detail || (e as { message?: string })?.message || String(e);
        return;
      }
      // v2.1.13 pairing: switching to a remote machine is the natural
      // "about to use it" moment — probe once (dedupe lives in the store)
      // so a stale remote CLI surfaces without anyone opening settings.
      if (name) void checkRemoteCliVersion(name);
    },

    lastSaved,
    saveState,
    error,
    loaded,
    cacheUsage,
    cacheBusy,
    cacheError,
    cacheLog,
    loadCacheUsage,
    runCacheCleanup,
    dockerReport,
    dockerBusy,
    dockerRebuilding,
    dockerError,
    dockerLog,
    loadDockerScan,
    scanDockerResources,
    runDockerCleanup,
    runDockerRebuild,
    checkHostProxyResources: () => ipc.checkHostProxyResources(),
    hostProxyStatus: () => ipc.hostProxyStatus(),
    enableHostProxy: () => ipc.enableHostProxy(),
    disableHostProxy: (revision?: string) => ipc.disableHostProxy(revision),
    async openDockerReset(): Promise<void> {
      if (targetRef.value?.kind === "remote") return;
      await ipc.openDockerReset();
    },
    readOnly,
    corrupted,
    dirty,
    load,
    patch,
    cancel,
    save,
    reset,
  };
});
