<script setup lang="ts">
import CliDiagnosis from "./CliDiagnosis.vue";
/**
 * W2 (shell-redesign, user ruling a/b): the VS Code-style IN-WINDOW menu
 * bar — 操作 / 编辑 / 帮助. Dropdowns teleport to body (zoom-aware via
 * useTeleportedZoom). The 操作 menu's window items are W3-aware: until
 * one-window-per-workspace lands they open workspace TABS (the launcher);
 * the labels match the user's ruling verbatim so W3 only swaps the action.
 *
 * v1 semantics:
 * - 新建窗口 → launcher page (W3: a real WebviewWindow)
 * - 从文件夹打开工作区 → OS folder dialog, then the recent-open flow
 *   (target switch + existence probe + selectRecentWorkspace)
 * - 打开最近的工作区 / 从远程机器打开工作区 → same flow by path / machine
 * - 编辑：设置（Ctrl+,）、命令面板（Ctrl+Shift+P）
 * - 帮助：关于（the doctor dialog carries the version quartet）、文档
 */
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { open } from "@tauri-apps/plugin-dialog";
import { openUrl } from "@tauri-apps/plugin-opener";
import { getVersion } from "@tauri-apps/api/app";
import { useRuntimeStore } from "../stores/runtime";
import { useWorkspacesStore } from "../stores/workspaces";
import { useSettingsStore } from "../stores/settings";
import { useTeleportedZoom } from "../lib/useTeleportedZoom";
import { useDoctorStore } from "../stores/doctor";
import { useUpdateStore } from "../stores/update";
import { useToastStore } from "../stores/toast";
import { openWorkspaceWindow } from "../lib/workspaceWindow";
import { configuredMachineName } from "../lib/workspaceMachines";

const { t } = useI18n();
const facade = useRuntimeStore();
const doctor = useDoctorStore();
const ws = useWorkspacesStore();
const settings = useSettingsStore();
const { zoomStyle } = useTeleportedZoom();
const toast = useToastStore();
const aboutOpen = ref(false);
const aboutAppVersion = ref("");
let updateCheckGeneration = 0;
const aboutPlatform = computed(() => navigator.userAgent);

// P2-2 → W3: the global status label rides the menu bar's right end now
// (the workspace strip is retired). Same quiet-text language.
const STATUS_KEY: Record<string, string> = {
  picker: "app.status.picker",
  preflight: "app.preflight",
  summary: "app.status.summary",
  starting: "app.starting",
  cancelled: "app.status.cancelled",
  building: "app.status.building",
  conflict: "app.status.conflict",
  ready: "app.status.ready",
  stopping: "app.stopping",
  error: "app.error.title",
};
const statusRaw = computed(() => facade.status);
const statusLabel = computed(() =>
  facade.dockerStarting
    ? t("app.dockerStartingStatus")
    : t(STATUS_KEY[facade.status] ?? "app.unknown")
);

const openMenu = ref<"ops" | "edit" | "help" | null>(null);
const menuBtn = ref<Record<string, HTMLButtonElement | null>>({});

function toggle(which: "ops" | "edit" | "help"): void {
  openMenu.value = openMenu.value === which ? null : which;
}

function closeMenu(): void {
  const which = openMenu.value;
  openMenu.value = null;
  if (which) menuBtn.value[which]?.focus();
}

function onDocMousedown(e: MouseEvent): void {
  const el = e.target as HTMLElement;
  if (!el.closest(".menubar") && !el.closest(".menubar-drop")) closeMenu();
}
function onKeydown(e: KeyboardEvent): void {
  if (e.key === "Escape" && openMenu.value) {
    e.preventDefault();
    closeMenu();
  }
}
onMounted(() => {
  document.addEventListener("mousedown", onDocMousedown);
  window.addEventListener("keydown", onKeydown, { capture: true });
});
onBeforeUnmount(() => {
  updateCheckGeneration++;
  document.removeEventListener("mousedown", onDocMousedown);
  window.removeEventListener("keydown", onKeydown, { capture: true });
});

/** The recent-open flow lifted out of the picker's onRecentClick (W2):
 * target switch on path-kind mismatch, existence probe, then the ACTIVE
 * launcher instance takes the path into its state machine. */
/** 手测 r3#3 + per-window targets (W3 follow-up): every window owns its
 * drive machine — a remote workspace window NEVER disturbs local windows
 * (the old global-target bug closed the local runtime: its poll rerouted
 * to the remote registry and reconcile recycled the "missing" container).
 * Click = new window, no confirm, no current-window churn. */
async function openByPath(path: string, machine?: string | null): Promise<void> {
  closeMenu();
  // Same rule as the picker (R4): a POSIX path names a REMOTE workspace.
  const pathRemote = path.startsWith("/");
  const targetMachine = machine
    ?? (pathRemote
      ? (settings.target?.machine?.name
        ?? settings.doc?.remoteMachines?.[0]?.name ?? null)
      : null);
  // 手测 r4#1 → r10: existence is checked against the path's OWN machine —
  // remote paths probe in the SPAWNED window's boot; local paths probe
  // here. A miss now opens the SAME remediation the picker offers (forget/
  // clear + lifecycle export, P1-3) — a bare toast left the dead record
  // dangling with no path to clean it.
  if (!targetMachine && !(await ws.workspacePathExists(path))) {
    // 手测 r11: FLOAT the remediation dialog — never openLauncher() here;
    // hijacking a window that hosts a live workspace orphaned it (the
    // strip is gone in W3 — no way back to it).
    ws.surfaceInvalidPath(path, targetMachine);
    return;
  }
  void openWorkspaceWindow({ workspace: path, machine: targetMachine });
}

async function openFromFolder(): Promise<void> {
  closeMenu();
  const picked = await open({
    directory: true, multiple: false, title: t("menubar.openFolder"),
  });
  if (typeof picked === "string") {
    void openWorkspaceWindow({ workspace: picked });
  }
}

const machines = computed(() => settings.doc?.remoteMachines ?? []);
function openFromMachine(machine: string): void {
  closeMenu();
  // A remote launcher window: its OWN drive target switches on boot; the
  // picker's remote browse carries the rest.
  void openWorkspaceWindow({ machine });
}

/** 手测 r2#1/#2: VS Code-style flyout, classified 本地/远程（按机器）——
 * the kinds must never silently mix (process-global drive target). */
function baseOf(p: string): string {
  return p.replace(/[\/]+$/, "").split(/[\/]/).pop() || p;
}
const recentsLocal = computed(() =>
  ws.recentWorkspaces
    .filter((r) => !r.machine_name && !r.path.startsWith("/"))
    .slice(0, 8)
    .map((r) => ({ path: r.path, machine: null as string | null, label: baseOf(r.path) })));
const recentsRemote = computed(() =>
  ws.recentWorkspaces
    .filter((r) => r.machine_name || r.path.startsWith("/"))
    .slice(0, 8)
    .map((r) => ({
      path: r.path,
      machine: configuredMachineName(settings.doc?.remoteMachines ?? [], r)
        ?? r.machine_name
        ?? null,
      label: baseOf(r.path),
    })));

function menuPos(which: string): { left: string; top: string } {
  const btn = menuBtn.value[which];
  if (!btn) return { left: "8px", top: "32px" };
  const r = btn.getBoundingClientRect();
  return { left: `${r.left}px`, top: `${r.bottom + 2}px` };
}

function newWindow(): void {
  closeMenu();
  void openWorkspaceWindow();
}
/** b5 (feedback 2026-09-22 #4): close the CURRENT workspace back to the
 * picker — a first-class entry alongside the four "open" items. Reuses
 * closeWorkspace (confirm → flushSave → instant removal → background
 * stop/remove/lease release). Gated to materialized ready/error runtimes:
 * starting et al. already have backToPicker/cancel, and closeWorkspace
 * would not cancelRuntimeStart (a background-materialized container race). */
const canCloseWorkspace = computed(() => {
  const r = ws.activeRuntime;
  return Boolean(r && r !== ws.launcher
    && (r.status.value === "ready" || r.status.value === "error"));
});
function closeCurrentWorkspace(): void {
  closeMenu();
  const r = ws.activeRuntime;
  if (r && r !== ws.launcher) void ws.closeWorkspace(r.id);
}
function openSettings(): void {
  closeMenu();
  ws.openSettingsTab();
}
function openPalette(): void {
  closeMenu();
  window.dispatchEvent(new CustomEvent("aisc:open-palette"));
}
function openDiagnostics(): void {
  closeMenu();
  doctor.openDialog();
}

async function openAboutWorkbench(): Promise<void> {
  closeMenu();
  aboutOpen.value = true;
  if (!aboutAppVersion.value) {
    aboutAppVersion.value = await getVersion().catch(() => "");
  }
}
async function openDocs(): Promise<void> {
  closeMenu();
  try {
    await openUrl("https://github.com/Wifabric/AISC#readme");
  } catch {
    toast.error(t("menubar.docs.openFailed"));
  }
}

/** A7 (D-8 自研): menu-level quick check; the full flow lives in settings
 * (关于与更新). Every branch is visible — a silent menu item is
 * indistinguishable from a dead one in the field. */
async function checkForUpdates(): Promise<void> {
  const generation = ++updateCheckGeneration;
  closeMenu();
  const update = useUpdateStore();
  const progress = toast.push(t("menubar.update.checking"), { kind: "progress" });
  try {
    const info = await update.check();
    toast.dismiss(progress);
    if (generation !== updateCheckGeneration) return;
    if (!info || info.note?.trim()) {
      toast.error(t("menubar.update.failed", {
        reason: info?.note || update.error || t("menubar.update.unknownError"),
      }));
      return;
    }
    if (info.updateAvailable) {
      toast.success(t("menubar.update.available", { version: info.latest || "?" }));
      ws.openSettingsTab();
    } else {
      toast.success(t("menubar.update.upToDate", { version: info.current }));
    }
  } catch (e) {
    toast.dismiss(progress);
    if (generation !== updateCheckGeneration) return;
    toast.error(t("menubar.update.failed", {
      reason: (e as { message?: string })?.message ?? String(e),
    }));
  }
}
</script>

<template>
  <div class="menubar" role="menubar" :aria-label="t('menubar.label')">
    <button
      :ref="(el) => (menuBtn['ops'] = el as HTMLButtonElement | null)"
      class="menubar-btn"
      :class="{ open: openMenu === 'ops' }"
      aria-haspopup="menu"
      :aria-expanded="openMenu === 'ops'"
      @click="toggle('ops')"
    >{{ t("menubar.ops") }}</button>
    <button
      :ref="(el) => (menuBtn['edit'] = el as HTMLButtonElement | null)"
      class="menubar-btn"
      :class="{ open: openMenu === 'edit' }"
      aria-haspopup="menu"
      :aria-expanded="openMenu === 'edit'"
      @click="toggle('edit')"
    >{{ t("menubar.edit") }}</button>
    <button
      :ref="(el) => (menuBtn['help'] = el as HTMLButtonElement | null)"
      class="menubar-btn"
      :class="{ open: openMenu === 'help' }"
      aria-haspopup="menu"
      :aria-expanded="openMenu === 'help'"
      @click="toggle('help')"
    >{{ t("menubar.help") }}</button>

    <span class="mb-spacer" />
    <span class="mb-status" :data-status="statusRaw" :title="statusLabel">
      {{ statusLabel }}
    </span>
    <!-- b5 (feedback #4): one-click close-current-workspace, mirroring the
         操作 menu entry (same gate, same closeWorkspace chain). -->
    <button
      v-if="canCloseWorkspace"
      class="menubar-btn mb-close-ws"
      :title="t('menubar.closeWorkspace')"
      :aria-label="t('menubar.closeWorkspace')"
      @click="closeCurrentWorkspace"
    >{{ t("menubar.closeWorkspace") }}</button>

    <Teleport to="body">
      <ul
        v-if="openMenu"
        class="menubar-drop menu"
        role="menu"
        :style="{ ...menuPos(openMenu), ...zoomStyle }"
      >
        <template v-if="openMenu === 'ops'">
          <li role="menuitem" tabindex="0" @click="newWindow">
            {{ t("menubar.newWindow") }}
          </li>
          <li role="menuitem" tabindex="0" @click="openFromFolder">
            {{ t("menubar.openFolder") }}
          </li>
          <!-- 手测 r2#1: VS Code-style flyout — hover reveals the classified
               recents (本地 first, 远程 grouped under the machine rule). -->
          <li
            v-if="recentsLocal.length || recentsRemote.length"
            class="has-sub"
            role="menuitem"
            tabindex="0"
            aria-haspopup="menu"
          >
            {{ t("menubar.openRecent") }}<span class="sub-arrow">▸</span>
            <ul class="menubar-sub" role="menu">
              <li v-if="recentsLocal.length" class="sub-head local" role="presentation">
                <span class="kind-badge">{{ t("menubar.groupLocal") }}</span>
              </li>
              <li
                v-for="r in recentsLocal"
                :key="[r.machine ?? 'path', r.path].join(':')"
                class="recent"
                role="menuitem"
                tabindex="0"
                @click="openByPath(r.path, r.machine)"
              >
                <span class="recent-name">{{ r.label }}</span>
                <span v-if="r.machine" class="kind-badge">{{ r.machine }}</span>
                <span class="recent-path">{{ r.path }}</span>
              </li>
              <li v-if="recentsRemote.length" class="sub-head remote" role="presentation">
                <span class="kind-badge">{{ t("menubar.groupRemote") }}</span>
              </li>
              <li
                v-for="r in recentsRemote"
                :key="[r.machine ?? 'path', r.path].join(':')"
                class="recent"
                role="menuitem"
                tabindex="0"
                @click="openByPath(r.path, r.machine)"
              >
                <span class="recent-name">{{ r.label }}</span>
                <span v-if="r.machine" class="kind-badge">{{ r.machine }}</span>
                <span class="recent-path">{{ r.path }}</span>
              </li>
              <li v-if="!recentsLocal.length && !recentsRemote.length" class="dim" role="presentation">
                {{ t("menubar.noRecents") }}
              </li>
            </ul>
          </li>
          <li class="sep" role="separator" />
          <!-- 手测 r3#1: multi-machine flyout — one entry per configured
               machine (a machine-only window = remote launcher). -->
          <li
            class="has-sub"
            role="menuitem"
            tabindex="0"
            aria-haspopup="menu"
          >
            {{ t("menubar.openRemote") }}<span class="sub-arrow">▸</span>
            <ul class="menubar-sub" role="menu">
              <li
                v-for="m in machines"
                :key="m.name"
                role="menuitem"
                tabindex="0"
                @click="openFromMachine(m.name)"
              >
                <span class="recent-name">{{ m.name }}</span>
                <span class="recent-path">{{ m.user ? `${m.user}@` : "" }}{{ m.host }}</span>
              </li>
              <li v-if="!machines.length" class="dim" role="presentation">
                {{ t("menubar.noMachines") }}
              </li>
            </ul>
          </li>
          <!-- b5 (feedback #4): close-current-workspace (danger-adjacent:
               confirm protects the irreversible container removal). -->
          <li
            v-if="canCloseWorkspace"
            role="menuitem"
            tabindex="0"
            class="ops-close"
            @click="closeCurrentWorkspace"
          >
            {{ t("menubar.closeWorkspace") }}
          </li>
        </template>
        <template v-else-if="openMenu === 'edit'">
          <li role="menuitem" tabindex="0" @click="openSettings">
            {{ t("workspbar.settings") }}
            <kbd>Ctrl+,</kbd>
          </li>
          <li role="menuitem" tabindex="0" @click="openPalette">
            {{ t("palette.title") }}
            <kbd>Ctrl+Shift+P</kbd>
          </li>
        </template>
        <template v-else>
          <li role="menuitem" tabindex="0" @click="checkForUpdates">
            {{ t("menubar.checkUpdate") }}
          </li>
          <li role="menuitem" tabindex="0" @click="openDiagnostics">
            {{ t("menubar.diagnostics") }}
          </li>
          <li role="menuitem" tabindex="0" @click="openAboutWorkbench">
            {{ t("menubar.about") }}
          </li>
          <li role="menuitem" tabindex="0" @click="openDocs">
            {{ t("menubar.helpDocs") }}
          </li>
        </template>
      </ul>
    </Teleport>
    <div v-if="aboutOpen" class="about-overlay" data-testid="about-overlay" @mousedown.self="aboutOpen = false">
      <div class="about-dialog" role="dialog" aria-modal="true" :aria-label="t('menubar.about')" data-testid="about-dialog">
        <header>
          <h3>{{ t("menubar.about") }}</h3>
          <button type="button" :aria-label="'close'" @click="aboutOpen = false">✕</button>
        </header>
        <dl>
          <div><dt>Workbench</dt><dd>{{ aboutAppVersion || t("menubar.about.unknown") }}</dd></div>
          <div><dt>AISC CLI</dt><dd>{{ facade.capability?.version_info?.cli_version || t("menubar.about.unknown") }}</dd></div>
          <div><dt>Bundle</dt><dd>{{ facade.capability?.version_info?.bundle_version || t("menubar.about.unknown") }}</dd></div>
          <div><dt>Workbench Image</dt><dd>{{ facade.capability?.version_info?.image_version || t("menubar.about.unknown") }}</dd></div>
          <div><dt>Claude Code</dt><dd>{{ facade.capability?.version_info?.claude_version || t("menubar.about.unknown") }}</dd></div>
          <div><dt>Python</dt><dd>{{ facade.capability?.version_info?.python_version || t("menubar.about.unknown") }}</dd></div>
          <div><dt>Platform</dt><dd>{{ aboutPlatform }}</dd></div>
        </dl>
        <CliDiagnosis :report="facade.capability" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.menubar {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 2px 8px;
  background: var(--surface);
  border-bottom: var(--border-w) solid var(--border);
}
.menubar-btn {
  background: none;
  border: none;
  color: var(--text-2);
  font-size: var(--font-sm);
  padding: 3px 10px;
  border-radius: var(--radius-sm);
  cursor: pointer;
}
.menubar-btn:hover { background: var(--surface-hover); color: var(--text); }
.menubar-btn.open { background: var(--accent-soft); color: var(--accent); }
.mb-spacer { flex: 1; }
.mb-status {
  font-size: var(--font-sm);
  color: var(--text-muted);
  white-space: nowrap;
}
.mb-status[data-status="ready"] { color: var(--success); }
.mb-status[data-status="error"],
.mb-status[data-status="blocked"] { color: var(--error); }
@media (max-width: 700px) { .mb-status { display: none; } } /* compact: keep the bar readable */
</style>

<style>
/* Unscoped: the dropdown teleports to body (outside any scoped boundary). */
.menubar-drop {
  position: fixed;
  z-index: var(--z-menu);
  min-width: 240px;
  margin: 0;
  padding: 4px 0;
  list-style: none;
  background: var(--surface-2);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-menu);
}
.menubar-drop li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 14px;
  font-size: var(--font-sm);
  color: var(--text-2);
  cursor: pointer;
  white-space: nowrap;
}
.menubar-drop li:hover { background: var(--accent-soft); color: var(--text); }
.menubar-drop li.sep { height: 1px; padding: 0; margin: 4px 8px; background: var(--border); }
.menubar-drop li.dim { color: var(--text-faint); cursor: default; }
/* 手测 r2#1: the flyout submenu — hover (or focus-within) reveals it. */
.menubar-drop li.has-sub { position: relative; }
.menubar-drop li.has-sub .sub-arrow { color: var(--text-faint); }
.menubar-drop li.has-sub .menubar-sub {
  display: none;
  position: absolute;
  left: 100%;
  top: -5px;
  min-width: 320px;
  margin: 0;
  padding: 4px 0;
  list-style: none;
  background: var(--surface-2);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-menu);
}
.menubar-drop li.has-sub:hover .menubar-sub,
.menubar-drop li.has-sub:focus-within .menubar-sub { display: block; }
.menubar-sub .sub-head {
  padding: 4px 14px 2px;
  font-size: var(--font-xs);
  color: var(--text-faint);
  letter-spacing: 0.5px;
  cursor: default;
}
/* 手测 r3#2: kind badges — LOCAL reads neutral, REMOTE carries the accent
 * so the machine boundary is unmissable at a glance. */
.menubar-sub .sub-head .kind-badge {
  display: inline-block;
  margin-right: 6px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  font-weight: 600;
}
.menubar-sub .sub-head.local .kind-badge {
  background: var(--surface-3);
  color: var(--text-2);
}
.menubar-sub .sub-head.remote .kind-badge {
  background: var(--accent-soft);
  color: var(--accent);
}
.menubar-sub li.recent { padding: 5px 14px; }
/* 手测 r1#1: VS Code-style recents — name bold, full path dimmed below. */
.menubar-drop li.recent {
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  padding: 5px 14px;
}
.menubar-drop li.recent .recent-name { font-weight: 600; color: var(--text); }
.menubar-drop li.recent .recent-path {
  font-size: var(--font-xs);
  color: var(--text-faint);
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.menubar-drop kbd {
  font-family: inherit;
  font-size: var(--font-xs);
  color: var(--text-muted);
}

.about-overlay { position:fixed; inset:0; z-index:96; background:var(--scrim,rgba(0,0,0,.4)); display:flex; align-items:center; justify-content:center; }
.about-dialog { width:min(480px,90vw); padding:var(--space-3); background:var(--surface); border:var(--border-w) solid var(--border-strong); border-radius:var(--radius-md); box-shadow:var(--shadow-menu); }
.about-dialog header { display:flex; align-items:center; justify-content:space-between; gap:var(--space-2); }
.about-dialog h3 { margin:0; }
.about-dialog header button { border:none; background:none; color:var(--text-muted); cursor:pointer; }
.about-dialog dl { margin:var(--space-2) 0 0; display:grid; gap:var(--space-1); }
.about-dialog dl > div { display:grid; grid-template-columns:130px minmax(0,1fr); gap:var(--space-2); }
.about-dialog dt { color:var(--text-muted); }
.about-dialog dd { margin:0; min-width:0; overflow-wrap:anywhere; }
</style>
