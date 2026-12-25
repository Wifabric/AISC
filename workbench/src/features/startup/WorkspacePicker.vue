<script setup lang="ts">
import CliDiagnosis from "../../components/CliDiagnosis.vue";
/**
 * IDEA-3 (3c): the workspace picker, extracted from App.vue's inline block.
 * Renders inside the launcher's WorkspaceView — typed path / browse / recents
 * from the shared history. Facade-bound (only the ACTIVE view mounts).
 *
 * v2.1.7 S2 (⑦⑧): recents cap at 8 with an inline "show all" toggle;
 * right-click / kebab menu offers the destructive "forget this workspace"
 * flow (preview dialog → single-IPC transaction); clicking a recent whose
 * path no longer exists offers the record-only clear.
 */
import { computed, ref } from "vue";
import { useI18n } from "vue-i18n";
import { useRuntimeStore } from "../../stores/runtime";
import { useWorkspacesStore } from "../../stores/workspaces";
import { useSettingsStore } from "../../stores/settings";
import type { ForgetPreview } from "../../types";
import ForgetConfirmDialog from "./ForgetConfirmDialog.vue";
import InvalidPathDialog from "./InvalidPathDialog.vue";
import { configuredMachineName } from "../../lib/workspaceMachines";
import DirBrowser from "../../components/DirBrowser.vue";

const { t } = useI18n();
const store = useRuntimeStore();
const wsStore = useWorkspacesStore();

// --- R4b: which machine this Workbench drives (store-routed, F-A01) ---
const settings = useSettingsStore();
void settings.load();
const target = computed(() => settings.target);
const restricted = computed(() => target.value?.kind === "remote"
  ? settings.remoteVersions[target.value.machine?.name ?? ""]?.restricted
  : store.capability?.restricted);
const targetError = computed(() => settings.targetError);
const switchTarget = (name: string | null) => settings.switchTarget(name);

function basename(p: string): string {
  // Both separators — Windows paths are backslashed (round-4 fix).
  const parts = p.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || p;
}

function openEnteredWorkspace(): void {
  const machine = target.value?.kind === "remote" ? target.value.machine?.name : null;
  store.selectRecentWorkspace(store.workspace.trim(), machine);
}

// --- (⑦a) cap the recents at 8, inline expand/collapse ---
const RECENT_CAP = 8;
const expanded = ref(false);
const visibleRecents = computed(() => {
  const all = store.recentWorkspaces;
  if (expanded.value || all.length <= RECENT_CAP) return all;
  return all.slice(0, RECENT_CAP);
});
const hiddenCount = computed(
  () => store.recentWorkspaces.length - visibleRecents.value.length,
);

// --- (⑧) click guard: verify the path exists before launching preflight ---
// R4 (field #1/#5): a recent entry belongs to the machine its path names —
// a POSIX path is a REMOTE workspace. Clicking it under the wrong target
// auto-switches the drive target first (tunnels re-root), then probes.
const invalidPath = ref<string | null>(null);
const invalidMachine = ref<string | null>(null);
function isRemotePath(path: string): boolean {
  return path.startsWith("/");
}
function machineForRecent(record: {
  path: string;
  machine_name?: string | null;
  machine_host?: string | null;
}): string | null {
  const configured = configuredMachineName(settings.doc?.remoteMachines ?? [], record);
  if (configured) return configured;
  if (record.machine_name) return record.machine_name;
  // Legacy records could only encode POSIX as remote; Windows paths written
  // before b13 remain local. New records carry an explicit machine identity.
  if (isRemotePath(record.path)) {
    return target.value?.machine?.name
      ?? settings.doc?.remoteMachines?.[0]?.name ?? null;
  }
  return null;
}
/** D-2: the forget transaction keys its history removal by machine+path and
 * queries machine-scoped container labels, so the record's identity must
 * ride along — the path alone would leave the remote record in history. */
function machineForPath(path: string): string | null {
  const record = store.recentWorkspaces.find((w) => w.path === path);
  return record ? machineForRecent(record) : null;
}
async function onRecentClick(record: {
  path: string;
  machine_name?: string | null;
  machine_host?: string | null;
}): Promise<void> {
  const machine = machineForRecent(record);
  const current = target.value?.kind === "remote" ? target.value.machine?.name ?? null : null;
  if (machine !== current) await switchTarget(machine);
  const exists = await wsStore.workspacePathExists(record.path);
  if (!exists) {
    invalidPath.value = record.path;
    invalidMachine.value = machine;
    return;
  }
  store.selectRecentWorkspace(record.path, machine);
}
/* W3 手测 r11: dead-recent actions live in the workspaces store now
 * (shared with the app-level overlay); exportBusy stays local for the
 * ForgetConfirmDialog export hand-off. */
const exportBusy = ref(false);

// --- v2.1.13 zip-restore: import an exported lifecycle zip as a NEW
// workspace. Local target only (remote data roots are not importable).
const importOpen = ref(false);
const importZip = ref("");
const importTarget = ref("");
const importBusy = ref(false);
const importError = ref("");
const importDone = ref<{ files: number; skipped: number } | null>(null);
function openImport(): void {
  importOpen.value = !importOpen.value;
  importError.value = "";
  importDone.value = null;
}
async function onPickZip(): Promise<void> {
  const p = await wsStore.pickZipFile();
  if (p) importZip.value = p;
}
async function onPickTargetDir(): Promise<void> {
  const p = await wsStore.pickDirectory();
  if (p) importTarget.value = p;
}
async function onImport(): Promise<void> {
  if (importBusy.value) return;
  importBusy.value = true;
  importError.value = "";
  importDone.value = null;
  try {
    const r = await wsStore.importLifecycle(importZip.value, importTarget.value.trim());
    importDone.value = { files: r.files, skipped: r.skipped };
    // prefill the launcher input (no auto-preflight: the user keeps the
    // launch-timing control, single-flight flow unchanged)
    store.workspace = importTarget.value.trim();
  } catch (e) {
    importError.value = errText(e);
  } finally {
    importBusy.value = false;
  }
}

/** W3 手测 r11: close-then-act wrappers over the shared store actions (the
 * bare inline arrows left the dialog open — the original local handlers
 * cleared invalidPath FIRST; the tests caught the regression). */
function onInvalidClear(purgeData: boolean): void {
  const path = invalidPath.value;
  const machine = invalidMachine.value;
  invalidPath.value = null;
  invalidMachine.value = null;
  if (path) void wsStore.clearInvalidRecent(path, purgeData, machine);
}
async function onInvalidExport(): Promise<void> {
  const path = invalidPath.value;
  if (!path) return;
  exportBusy.value = true;
  try {
    await wsStore.exportInvalidRecent(path);
  } finally {
    exportBusy.value = false;
  }
}


// --- F2-B: remote directory browser. The chrome (search / hidden toggle /
// breadcrumbs / pick) now lives in the shared DirBrowser component
// (preview.5 R9); the picker keeps only the state + adapter that bind it to
// the workspace input. ---
const browseOpen = ref(false);
const browseInitial = ref<string | undefined>(undefined);

function isRemoteAbsolutePath(path: string): boolean {
  return path.startsWith("/") || /^[A-Za-z]:[\\/]/.test(path);
}

function onBrowse(): void {
  if (target.value?.kind === "remote") {
    // Start where the input points when it already names a remote path.
    const cur = store.workspace.trim();
    browseInitial.value = isRemoteAbsolutePath(cur) ? cur : undefined;
    browseOpen.value = true;
  } else {
    store.pickWorkspace();
  }
}

async function listRemote(path: string | undefined, includeHidden: boolean) {
  const r = await wsStore.browseRemote(path, includeHidden);
  if (!r) throw new Error(wsStore.browseError ?? "browse failed");
  return r;
}

function onBrowseChoose(path: string): void {
  store.workspace = path;
  browseOpen.value = false;
}

// --- (⑦b) context menu: forget this workspace ---
const menuFor = ref<string | null>(null);
const menuLeft = ref(0);
const menuRight = ref<number | null>(null);
const menuTop = ref(0);
/** Live .app zoom (font_scale): the menu is position:fixed INSIDE the
 * zoomed .app, which re-scales fixed offsets — viewport pixels must be
 * divided by the zoom (Stage 11 two-space model, re-hit 2026-08-27). */
function appZoom(): number {
  const el = document.querySelector(".app");
  const z = el ? parseFloat(getComputedStyle(el).zoom || "1") : 1;
  return Number.isFinite(z) && z > 0 ? z : 1;
}
/** Anchor by viewport px; `fromRight` right-aligns (kebab path) so the
 * menu's own zoom-scaled WIDTH never shifts the anchor (0.8× manual test:
 * a fixed -170px left-offset over/undershot at every zoom but 1.5). */
function openMenuAt(path: string, vx: number, vy: number, fromRight?: number): void {
  const z = appZoom();
  menuFor.value = path;
  menuTop.value = Math.round(vy / z);
  if (fromRight !== undefined) {
    menuRight.value = Math.round(fromRight / z);
    menuLeft.value = 0;
  } else {
    menuLeft.value = Math.round(vx / z);
    menuRight.value = null;
  }
}
function openMenu(path: string, vx: number, vy: number): void {
  openMenuAt(path, vx, vy);
}
function openMenuAtButton(path: string, e: MouseEvent): void {
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
  openMenuAt(path, 0, r.bottom + 4, window.innerWidth - r.right + 8);
}
function closeMenu(): void {
  menuFor.value = null;
}
const menuStyle = computed(() =>
  menuRight.value !== null
    ? { right: `${menuRight.value}px`, top: `${menuTop.value}px` }
    : { left: `${menuLeft.value}px`, top: `${menuTop.value}px` },
);

const forgetPreview = ref<ForgetPreview | null>(null);
/** Machine identity captured when the forget dialog opens (D-2). */
const forgetMachine = ref<string | null>(null);
const forgetBusy = ref(false);
const forgetError = ref<string | null>(null);
/** Rejected Tauri commands arrive as serialized WorkbenchError OBJECTS —
 * String(e) rendered "[object Object]" (2026-08-27 manual test). The real
 * detail rides `technical_detail` (snake_case wire shape). */
function errText(e: unknown): string {
  if (e instanceof Error) return e.message;
  const w = e as { technical_detail?: string; message?: string; code?: string };
  const body = w?.technical_detail || w?.message || "";
  const code = w?.code ? ` (${w.code})` : "";
  return (body ? `${body}${code}` : code || JSON.stringify(e));
}
async function startForget(path: string): Promise<void> {
  closeMenu();
  forgetMachine.value = machineForPath(path);
  forgetError.value = null;
  try {
    forgetPreview.value = await wsStore.forgetPreview(path);
  } catch (e) {
    forgetError.value = errText(e);
    forgetPreview.value = null;
  }
}
/** 2.1.11 P1-3: rescue-export from the forget dialog (memories/configs as
 * zip; the dialog stays open — the destructive confirm is still manual). */
async function exportForgetLifecycle(): Promise<void> {
  const preview = forgetPreview.value;
  if (!preview || exportBusy.value) return;
  exportBusy.value = true;
  try {
    await wsStore.exportLifecycle(preview.workspacePath);
  } catch {
    /* best-effort rescue path */
  } finally {
    exportBusy.value = false;
  }
}

async function confirmForget(): Promise<void> {
  const preview = forgetPreview.value;
  if (!preview || forgetBusy.value) return;
  forgetBusy.value = true;
  try {
    await wsStore.forgetWorkspace(preview.workspacePath, forgetMachine.value ?? undefined);
    forgetPreview.value = null;
  } catch (e) {
    // CAS conflict / transient failure: keep the dialog open with the error
    // — the store has reloaded its revision, so a retry is meaningful.
    forgetError.value = errText(e);
  } finally {
    forgetBusy.value = false;
  }
}
</script>

<template>
  <div class="picker">
    <h2>{{ t("picker.title") }}</h2>
    <div class="row">
      <input
        v-model="store.workspace"
        class="workspace"
        :placeholder="t('picker.placeholder')"
        @keyup.enter="openEnteredWorkspace()"
      />
      <!-- F2-B: local keeps the native dialog; remote opens the fs.list
           browse popover (pinned at the remote $HOME). -->
      <button
        class="ui-button"
        :title="target?.kind === 'remote' ? t('picker.browseRemoteHint') : undefined"
        @click="onBrowse()"
      >{{ t("picker.browse") }}</button>
      <button class="ui-button primary" :disabled="!store.workspace.trim()" @click="openEnteredWorkspace()">{{ t("picker.next") }}</button>
    </div>
    <!-- v2.1.13 zip-restore: local target only (remote data roots are not
         importable — the export itself has no remote leg either). -->
    <div v-if="target?.kind !== 'remote'" class="row">
      <button class="ui-button" @click="openImport()">{{ t("picker.import.open") }}</button>
    </div>
    <div v-if="importOpen" class="recents ui-section import-box">
      <div class="recents-label ui-section-title">{{ t("picker.import.title") }}</div>
      <div class="row">
        <input
          v-model="importZip"
          class="workspace"
          :placeholder="t('picker.import.zipPh')"
          readonly
        />
        <button class="ui-button" @click="onPickZip()">{{ t("picker.import.pickZip") }}</button>
      </div>
      <div class="row">
        <input
          v-model="importTarget"
          class="workspace"
          :placeholder="t('picker.import.targetPh')"
        />
        <button class="ui-button" @click="onPickTargetDir()">{{ t("picker.browse") }}</button>
        <button
          class="ui-button primary"
          :disabled="!importZip || !importTarget.trim() || importBusy"
          @click="onImport()"
        >{{ t("picker.import.go") }}</button>
      </div>
      <p class="hint">{{ t("picker.import.hint") }}</p>
      <p v-if="importError" class="forget-error" role="alert">{{ importError }}</p>
      <p v-if="importDone" class="hint">
        {{ t("picker.import.done", { files: importDone.files, skipped: importDone.skipped }) }}
      </p>
    </div>
    <!-- R4b: machine switcher — local machine or a settings.remoteMachines
         entry. Switching tears every tunnel down (backend) and re-roots all
         ops on the new machine. -->
    <div class="target-row">
      <span class="target-label">{{ t("picker.target.label") }}</span>
      <select
        class="target-select"
        :value="target?.machine?.name ?? ''"
        @change="switchTarget(($event.target as HTMLSelectElement).value || null)"
      >
        <option value="">{{ t("picker.target.local") }}</option>
        <option v-for="m in settings.doc?.remoteMachines ?? []" :key="m.name" :value="m.name">
          {{ m.name }} ({{ m.user ? `${m.user}@` : "" }}{{ m.host }}{{ m.port ? `:${m.port}` : "" }})
        </option>
      </select>
      <span v-if="target?.kind === 'remote'" class="target-badge">{{ t("picker.target.remoteOn", { name: target.machine?.name }) }}</span>
      <!-- v2.1.13 remote CLI pairing: soft "needs update" badge (verdict from
           the settings store's probe cache; switchTarget probes once). -->
      <span
        v-if="target?.kind === 'remote' && settings.remoteVersions[target.machine?.name ?? '']?.verdict === 'behind'"
        class="target-badge needs-update"
      >{{ t("picker.target.needsUpdate") }}</span>
    </div>
    <CliDiagnosis v-if="target?.kind !== 'remote'" :report="store.capability" allow-switch @bundled="store.useBundledCli()" @pick="store.pickAndPinCli()" />
    <p v-if="restricted?.length" role="status" class="hint">
      {{ t("picker.target.restricted", { missing: restricted.join(", ") }) }}
    </p>
    <p v-if="targetError" class="forget-error" role="alert">{{ targetError }}</p>

    <p class="hint">{{ t("picker.hint") }}</p>

    <div v-if="store.recentWorkspaces.length" class="recents ui-section">
      <div class="recents-label ui-section-title">{{ t("picker.recents") }}</div>
      <ul>
        <li v-for="w in visibleRecents" :key="[w.machine_name ?? 'local', w.path].join(':')">
          <div class="recent-wrap">
            <button
              class="recent ui-section-row interactive"
              :title="w.path"
              @click="onRecentClick(w)"
              @contextmenu.prevent="openMenu(w.path, $event.clientX, $event.clientY)"
            >
              <span class="r-name">{{ basename(w.path) }}</span>
              <span
                class="r-machine"
                :title="w.machine_host ?? w.path"
              >{{ machineForRecent(w) ?? (isRemotePath(w.path) ? t("picker.target.remoteTag") : t("picker.target.local")) }}</span>
              <span class="r-path">{{ w.path }}</span>
            </button>
            <button
              class="kebab"
              :aria-label="t('picker.rowMenu')"
              :aria-haspopup="menuFor === w.path ? 'true' : undefined"
              aria-expanded="false"
              @click="openMenuAtButton(w.path, $event)"
              @keydown.escape="closeMenu"
            >⋯</button>
          </div>
        </li>
      </ul>
      <button v-if="hiddenCount > 0" class="expand ui-button quiet" @click="expanded = true">
        {{ t("picker.showAll", { n: hiddenCount }) }}
      </button>
      <button v-else-if="expanded && store.recentWorkspaces.length > RECENT_CAP" class="expand ui-button quiet" @click="expanded = false">
        {{ t("picker.collapse") }}
      </button>
    </div>

    <!-- right-click / kebab context menu (single destructive action). Inside
         .app (inherits the font-scale zoom) with viewport coords divided by
         the live zoom — the Stage 11 two-space model. -->
    <div v-if="menuFor" class="ctx-overlay" @mousedown="closeMenu" @contextmenu.prevent="closeMenu" />
    <div
      v-if="menuFor"
      class="ctx"
      role="menu"
      :style="menuStyle"
      @keydown.escape="closeMenu"
    >
      <button role="menuitem" class="ctx-item danger" @click="startForget(menuFor)">
        {{ t("picker.ctxForget") }}
      </button>
    </div>

    <p v-if="forgetError && !forgetPreview" class="forget-error" role="alert">{{ forgetError }}</p>

    <ForgetConfirmDialog
      v-if="forgetPreview"
      :preview="forgetPreview"
      :busy="forgetBusy"
      :error="forgetError"
      v-model:export-busy="exportBusy"
      @close="forgetPreview = null; forgetError = null"
      @confirm="confirmForget"
      @export="exportForgetLifecycle"
    />
    <InvalidPathDialog
      v-if="invalidPath"
      :path="invalidPath"
      :busy="exportBusy"
      @close="invalidPath = null"
      @clear="onInvalidClear"
      @export="onInvalidExport"
    />
    <!-- F2-B: remote directory browser (shared DirBrowser, preview.5 R9). -->
    <DirBrowser
      v-if="browseOpen"
      :list="listRemote"
      :initial="browseInitial"
      @confirm="onBrowseChoose"
      @close="browseOpen = false"
    />
  </div>
</template>

<style scoped>
.picker {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-4);
  color: var(--text-2);
}
.picker h2 { margin: 0; font-size: var(--font-xl); font-weight: 600; color: var(--text); }
.picker .row { display: flex; gap: var(--space-2); width: 560px; max-width: 90vw; }
.target-row { display: flex; align-items: center; gap: var(--space-2); font-size: var(--font-sm); }
.target-label { color: var(--text-muted); }
.target-select {
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-sm); padding: 0 var(--space-2);
}
.target-badge {
  color: var(--info); font-size: var(--font-xs);
  border: 1px solid currentColor; border-radius: var(--radius-sm); padding: 0 6px;
}
.target-badge.needs-update { color: var(--warn); border-color: var(--warn); }
.picker .hint { font-size: var(--font-sm); color: var(--text-muted); margin: 0; }
/* 10d: recents reuse the .ui-section inset-grouped card; rows come from
 * .ui-section-row (padding/hover/dividers), so only content styles stay. */
.recents { width: 560px; max-width: 90vw; }
.recents ul { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; }
.recents li { width: 100%; }
.recents li:first-of-type .recent { border-top: none; }
.recent-wrap { display: flex; align-items: stretch; width: 100%; }
.recent {
  /* Grid with fixed name column: every row aligns regardless of name/path
   * length (user round-2 feedback — flex rows misaligned on long names). */
  flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1.4fr);
  align-items: center; gap: var(--space-2); text-align: left;
  background: transparent; color: var(--text-2);
  border: none; font-size: var(--font-sm); cursor: pointer;
  overflow: hidden; /* B-01: long folder names must truncate, not overflow */
}
.recent:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: calc(-1 * var(--focus-ring-offset)); }
.r-name {
  color: var(--text-2); font-weight: 500;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.r-machine {
  color: var(--info); font-size: var(--font-xs); border: 1px solid currentColor;
  border-radius: var(--radius-sm); padding: 0 4px; flex: none;
  white-space: nowrap; max-width: 120px; overflow: hidden; text-overflow: ellipsis;
}
.r-path {
  flex: 1; min-width: 0; /* flex ellipsis needs min-width: 0 */
  color: var(--text-muted); font-family: var(--font-mono); font-size: var(--font-xs);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.kebab {
  flex: none; width: 28px; border: none; background: transparent; color: var(--text-muted);
  cursor: pointer; font-size: var(--font-md); border-radius: var(--radius-sm);
}
.kebab:hover, .kebab:focus-visible { background: var(--surface-hover); color: var(--text); }
.kebab:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: calc(-1 * var(--focus-ring-offset)); }
.expand {
  margin-top: var(--space-1); align-self: stretch; width: 100%;
  text-align: center; font-size: var(--font-sm);
}
.workspace {
  flex: 1; min-width: 0; background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-md); padding: var(--space-1) var(--space-3); font-size: var(--font-base);
}
/* --- context menu --- */
.ctx-overlay { position: fixed; inset: 0; z-index: 80; }
.ctx {
  position: fixed; z-index: 81;
  background: var(--surface); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  box-shadow: var(--shadow-menu); padding: var(--space-1); min-width: 160px;
}
.ctx-item {
  display: block; width: 100%; text-align: left; padding: var(--space-1) var(--space-2);
  background: transparent; border: none; border-radius: var(--radius-sm);
  font-size: var(--font-sm); cursor: pointer; color: var(--text-2);
}
.ctx-item:hover, .ctx-item:focus-visible { background: var(--surface-hover); color: var(--text); }
.ctx-item.danger { color: var(--error-fg); }
.ctx-item:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: calc(-1 * var(--focus-ring-offset)); }
.forget-error { color: var(--error-fg); font-size: var(--font-sm); margin: 0; max-width: 560px; }
</style>
