<script setup lang="ts">
/**
 * Shared settings form (Step 3 / G-01; IDEA-1 S2; IDEA-3 3d: tab-only — the
 * pre-runtime modal dialog is retired, Settings is a workspace-layer tab).
 *
 * Load/save/reset against the typed settings backend, per-field errors and
 * effective-scope markers (02 §三.4 table). Defaults and bounds live in Rust -
 * this view renders whatever `load_settings` returns. Chrome belongs to the
 * parent; the status strip (dirty/saved) renders here because the pane has no
 * header of its own.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { confirm } from "@tauri-apps/plugin-dialog";
import { useSettingsStore } from "../../stores/settings";
import { useImageRebuildStore } from "../../stores/imageRebuild";
import { useUpdateStore } from "../../stores/update";
import { buildSearchMatcher } from "../../lib/search";
import type { TerminalSettings, UiSettings, WindowSettings } from "../../types";

const { t } = useI18n();
const store = useSettingsStore();
const rebuild = useImageRebuildStore();
const update = useUpdateStore();
const supportsInstaller = update.supportsInstaller();
const proxyChecking = ref(false);
const proxyVersion = ref("");
const proxyNeedsRepair = ref(false);
async function checkHostProxy() {
  if (proxyChecking.value) return;
  proxyChecking.value = true;
  proxyVersion.value = "";
  proxyNeedsRepair.value = false;
  try {
    proxyVersion.value = await store.checkHostProxyResources();
  } catch {
    proxyNeedsRepair.value = true;
  } finally {
    proxyChecking.value = false;
  }
}
const confirmationPending = ref(false);
const showDockerReset = ref(false);
const dockerResetOpening = ref(false);
const dockerResetError = ref("");
async function onDockerReset() {
  if (dockerResetOpening.value || store.target?.kind === "remote") return;
  showDockerReset.value = true;
  dockerResetError.value = "";
  dockerResetOpening.value = true;
  try { await store.openDockerReset(); }
  catch (e) { dockerResetError.value = String(e); }
  finally { dockerResetOpening.value = false; }
}
let disposed = false;
onBeforeUnmount(() => { disposed = true; });

// b13: human-readable download progress.
const fmtBytes = (n: number): string => {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0, v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(1)} ${units[i]}`;
};
const dlPercent = computed(() => {
  const total = update.total ?? 0;
  if (!total) return 0;
  return Math.min(100, Math.round((update.downloaded / total) * 100));
});
const emit = defineEmits<{ close: []; openNetwork: [] }>();

type EffectKind = "immediate" | "rebuild" | "restart";
interface FieldDef {
  key: string;
  labelKey: string;
  control: "select" | "number" | "text" | "checkbox" | "range";
  options?: { value: string; labelKey: string }[];
  /** Range slider bounds (control: "range"). Values match the Rust schema. */
  min?: number;
  max?: number;
  step?: number;
  effect: EffectKind;
  helpKey?: string;
}

const FIELDS: FieldDef[] = [
  { key: "ui.language", labelKey: "settings.ui.language", control: "select", options: [
    { value: "auto", labelKey: "settings.ui.language.auto" },
    { value: "zh-CN", labelKey: "settings.ui.language.zh" },
    { value: "en-US", labelKey: "settings.ui.language.en" },
  ], effect: "immediate" },
  { key: "ui.font_scale", labelKey: "settings.ui.fontScale", control: "range", min: 0.8, max: 1.5, step: 0.05, effect: "immediate" },
  { key: "ui.theme", labelKey: "settings.ui.theme", control: "select", options: [
    { value: "system", labelKey: "settings.ui.theme.system" },
    { value: "dark", labelKey: "settings.ui.theme.dark" },
    { value: "light", labelKey: "settings.ui.theme.light" },
  ], effect: "immediate" },
  { key: "ui.default_tab_agent", labelKey: "settings.ui.defaultTab", control: "select", options: [
    { value: "claude", labelKey: "tabbar.menu.claude" },
    { value: "codex", labelKey: "tabbar.menu.codex" },
    { value: "bash", labelKey: "tabbar.menu.bash" },
    { value: "cc-switch", labelKey: "tabbar.ccSwitchUi" },
  ], effect: "immediate", helpKey: "settings.ui.defaultTab.help" },
  { key: "ui.explorer_ignore", labelKey: "settings.ui.explorerIgnore", control: "text",
    effect: "immediate", helpKey: "settings.ui.explorerIgnore.help" },
  { key: "terminal.font_family", labelKey: "settings.term.fontFamily", control: "text",
    effect: "rebuild", helpKey: "settings.term.fontFamily.help" },
  { key: "terminal.font_size", labelKey: "settings.term.fontSize", control: "range", min: 10, max: 24, step: 1, effect: "immediate" },
  { key: "terminal.line_height", labelKey: "settings.term.lineHeight", control: "range", min: 1.0, max: 1.6, step: 0.05, effect: "immediate" },
  { key: "terminal.letter_spacing", labelKey: "settings.term.letterSpacing", control: "range", min: -1, max: 3, step: 1, effect: "immediate" },
  { key: "terminal.scrollback", labelKey: "settings.term.scrollback", control: "range", min: 1000, max: 50000, step: 1000, effect: "immediate" },
  { key: "terminal.renderer", labelKey: "settings.term.renderer", control: "select", options: [
    { value: "auto", labelKey: "settings.term.renderer.auto" },
    { value: "default", labelKey: "settings.term.renderer.default" },
    { value: "webgl", labelKey: "settings.term.renderer.webgl" },
  ], effect: "rebuild" },
  { key: "terminal.smooth_scroll_duration", labelKey: "settings.term.smoothScroll", control: "range", min: 0, max: 500, step: 10, effect: "immediate" },
  { key: "window.remember_geometry", labelKey: "settings.window.rememberGeometry", control: "checkbox", effect: "restart" },
  { key: "window.close_behavior", labelKey: "settings.window.closeBehavior", control: "select", options: [
    { value: "quit", labelKey: "settings.window.closeBehavior.quit" },
    { value: "minimize-to-tray", labelKey: "settings.window.closeBehavior.tray" },
  ], effect: "immediate" },
];

const EFFECT_KEY: Record<EffectKind, string> = {
  immediate: "settings.effect.immediate",
  rebuild: "settings.effect.rebuild",
  restart: "settings.effect.restart",
};

// Manual-test fix #1 (2026-09-06): P8 added 'performance' to the section
// list but not to GROUP_KEY — t(undefined) threw SyntaxError mid-render,
// breaking the App patch (settings chip switched, content stuck on the
// workspace, UI dead until restart). The Record<Group,...> typing below
// makes a future missing entry a COMPILE error, and the heading falls back
// to the raw group id instead of undefined.
const GROUPS = ["ui", "terminal", "window", "machines", "performance", "disk", "about"] as const;
type SettingsGroup = (typeof GROUPS)[number];
const GROUP_KEY: Record<SettingsGroup, string> = {
  ui: "settings.group.ui",
  terminal: "settings.group.terminal",
  window: "settings.group.window",
  machines: "settings.group.machines",
  performance: "settings.group.performance",
  disk: "settings.group.disk",
  about: "settings.group.about",
};

// --- P2-5 (手测裁决: VS Code 式左导航右内容 + 搜索) ---
/** The active nav section (no query = the pane shows exactly this one). */
const activeGroup = ref<SettingsGroup>("ui");
/** Search query — matches a group when its heading or any of its FIELDS'
 * labels match (shared matcher: substring > subsequence > /regex/). The
 * hand-rolled custom sections (hostTools/machines/performance/disk) match
 * on their heading only — their rows aren't FIELDS-driven. */
const query = ref("");
const queryText = computed(() => query.value.trim().toLowerCase());
function groupMatches(group: SettingsGroup): boolean {
  const q = queryText.value;
  if (!q) return true;
  const matcher = buildSearchMatcher(q);
  if (matcher === null) return true;
  const hay = [
    t(GROUP_KEY[group] ?? group),
    ...FIELDS.filter((f) => f.key.startsWith(`${group}.`)).map((f) => t(f.labelKey)),
  ].join(" ").toLowerCase();
  return matcher(hay) > 0;
}
const searching = computed(() => queryText.value.length > 0);
const visibleGroups = computed<SettingsGroup[]>(() => {
  if (!searching.value) return [activeGroup.value];
  return GROUPS.filter(groupMatches);
});
const hostProxy = ref<Awaited<ReturnType<typeof store.hostProxyStatus>> | null>(null);
const proxyBusy = ref(false);
const proxyImpactChanged = ref(false);
const retryAvailable = computed(() => hostProxy.value?.recovery?.some(item => item.exhausted));
let latestProxyRead = 0;
async function controlProxy(action: "hostProxyStatus" | "enableHostProxy" | "disableHostProxy") {
  if (proxyBusy.value) return;
  const request = ++latestProxyRead;
  proxyBusy.value = action !== "hostProxyStatus";
  try {
    const impact = hostProxy.value?.impact;
    if (action === "disableHostProxy" && impact) {
      const message = t("settings.proxy.confirmDisable", { workspaces: impact.workspaces.join("\n") });
      if (!await confirm(message, { kind: "warning" }) || disposed) return;
    }
    const status = action === "disableHostProxy"
      ? await store.disableHostProxy(impact?.revision)
      : await store[action]();
    if (!disposed && request === latestProxyRead) {
      hostProxy.value = status;
      if (action === "disableHostProxy") {
        proxyImpactChanged.value = status.phase !== "disabled" && status.impact?.revision !== impact?.revision;
      } else if (action === "enableHostProxy" || status.phase === "disabled") {
        proxyImpactChanged.value = false;
      }
    }
  } catch {
    if (request === latestProxyRead) hostProxy.value = null;
  } finally {
    if (request === latestProxyRead) proxyBusy.value = false;
  }
}
watch(() => visibleGroups.value.includes("about"), (visible, _, cleanup) => {
  if (!supportsInstaller || !visible) return;
  const refresh = () => void controlProxy("hostProxyStatus");
  refresh();
  const timer = window.setInterval(refresh, 3000);
  cleanup(() => window.clearInterval(timer));
});
function pickGroup(group: SettingsGroup): void {
  activeGroup.value = group;
  query.value = ""; // picking a nav entry always leaves search mode
}

// Explicit non-null section models (rendered only under `v-if="store.doc"`);
// the `?? {}` casts never render - defaults come from the backend.
const ui = computed<UiSettings>(() => store.doc?.ui ?? ({} as UiSettings));
const terminal = computed<TerminalSettings>(() => store.doc?.terminal ?? ({} as TerminalSettings));
const windowS = computed<WindowSettings>(() => store.doc?.window ?? ({} as WindowSettings));
/** F2: the host-tools whitelist working copy (mutated in place; rows with an
 * empty name/program are dropped server-side by the sanitizer). */
/** R4b: remote machine profiles working copy — same flow as hostTools. */
const machines = ref<import("../../types").RemoteMachine[]>(
  (store.doc?.remoteMachines ?? []).map((m) => ({ ...m })));
watch(
  () => store.doc,
  (d) => {
    machines.value = (d?.remoteMachines ?? []).map((m) => ({ ...m }));
  },
);
watch(machines, (rows) => {
  if (!store.doc) return;
  store.doc.remoteMachines = rows
    .filter((r) => r.name.trim() && r.host.trim())
    .map((r) => ({
      name: r.name,
      host: r.host,
      user: r.user || undefined,
      port: r.port || undefined,
      keyPath: r.keyPath || undefined,
    }));
}, { deep: true });

/** Explorer ignore names as a comma-separated string for the text input. */
const explorerIgnoreText = computed<string>({
  get: () => (ui.value.explorer_ignore ?? []).join(", "),
  set: (v: string) => {
    ui.value.explorer_ignore = v
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter((s) => s.length > 0);
  },
});

const issuesByField = computed(() => {
  const m: Record<string, string> = {};
  for (const i of store.doc?.issues ?? []) m[i.field] = i.reason;
  return m;
});

const saving = computed(() => store.saveState === "saving");
const savedFlash = ref(false);

// --- v2.1.13 remote CLI pairing (soft hint; hard gate unchanged) ---
const upgradeCmd = "pip install -U aisc-cli";
function onCheckVersion(name: string): void {
  void store.checkRemoteCliVersion(name);
}
async function onCopyUpgradeCmd(): Promise<void> {
  try {
    await navigator.clipboard.writeText(upgradeCmd);
  } catch {
    /* clipboard denied — the command text is visible next to the button */
  }
}

// --- v2.1.13 (docker-scan-fidelity): per-item inspection presentation ---
function formatBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  const units = ["B", "kB", "MB", "GB", "TB"];
  let v = n;
  let u = 0;
  while (v >= 1000 && u < units.length - 1) {
    v /= 1000;
    u += 1;
  }
  return `${v >= 100 ? Math.round(v) : v.toFixed(1)} ${units[u]}`;
}

/** PERF P8 (D-13): performance working copy (load/edit/save like hostTools;
 *  defaults mirror the Rust sanitizer). */
const perf = computed(() => store.doc?.performance);
const perfLowSpec = computed({
  get: () => perf.value?.lowSpec ?? false,
  set: (v: boolean) => {
    if (!store.doc) return;
    store.doc.performance = {
      lowSpec: v,
      containerMemory: perf.value?.containerMemory ?? "3g",
      containerCpus: perf.value?.containerCpus ?? 1.5,
    };
  },
});
const perfMemory = computed({
  get: () => perf.value?.containerMemory ?? "3g",
  set: (v: string) => {
    if (store.doc?.performance) store.doc.performance.containerMemory = v;
  },
});
const perfCpus = computed({
  get: () => perf.value?.containerCpus ?? 1.5,
  set: (v: number) => {
    if (store.doc?.performance) store.doc.performance.containerCpus = v;
  },
});
const lowSpecRamText = ref("");
const wslMsg = ref("");
async function onWslconfig() {
  const { confirm } = await import("@tauri-apps/plugin-dialog");
  const ok = await confirm(t("settings.perf.wslConfirm"));
  if (!ok) return;
  const { wslconfigMerge } = await import("../../lib/ipc");
  const changed = await wslconfigMerge(
    perfMemory.value || "3g",
    4,
    false, // auto mode: only ADD missing keys, never overwrite user values
  );
  wslMsg.value = changed
    ? t("settings.perf.wslWritten")
    : t("settings.perf.wslNoop");
}

onMounted(async () => {
  if (!store.loaded) await store.load();
  // b16: the disk page owns no second df model; Docker resources scan on
  // demand and populate the unified ownership + inspect summary.
  // P8: show the machine's RAM band (advisory only).
  try {
    const { lowSpecStatus } = await import("../../lib/ipc");
    const st = await lowSpecStatus();
    if (st.totalRam) {
      const gb = (st.totalRam / 1024 ** 3).toFixed(1);
      lowSpecRamText.value = st.lowSpec
        ? t("settings.perf.ramLow", { gb })
        : t("settings.perf.ramOk", { gb });
    }
  } catch {
    /* advisory only */
  }
});

async function onSave() {
  const outcome = await store.save();
  if (!outcome) return; // error banner shows the reason
  savedFlash.value = true;
  window.setTimeout(() => (savedFlash.value = false), 2000);
}

/** O7 (D-11): destructive-ish op — confirm, then the until-filtered prune. */
// --- B3 (2.1.12): docker resource admin (scan preview -> confirm -> act) ---
function dockerActionableCount(b: {
  owned: Array<{ id: string }>;
  legacy_owned: Array<{ id: string }>;
}): number {
  return new Set([...b.owned, ...b.legacy_owned].map((row) => row.id)).size;
}

interface DockerSummaryCard {
  key: string;
  label: string;
  value: string;
  reclaimable: number | null;
  reportOnly: boolean;
}
/** b3 (2.1.16 反馈 #9): card-grid summary — per-category count + reclaimable
 * plus a leading totals card, replacing the bare label/value row list. */
const dockerResourceSummary = computed(() => {
  const report = store.dockerReport;
  const inspect = store.inspectReport;
  if (!report) return null;
  const categoryCount = (key: string) => inspect?.categories?.[key]?.summary.count ?? 0;
  const reclaimable = (key: string) => inspect?.categories?.[key]?.summary.reclaimable_bytes ?? 0;
  const cards: DockerSummaryCard[] = [
    {
      key: "containers",
      label: t("settings.docker.rowContainers"),
      value: `${dockerActionableCount(report.containers)} / ${categoryCount("containers")}`,
      reclaimable: reclaimable("containers"),
      reportOnly: false,
    },
    {
      key: "images",
      label: t("settings.docker.rowImages"),
      value: `${dockerActionableCount(report.images)} / ${categoryCount("images")}`,
      reclaimable: reclaimable("images"),
      reportOnly: false,
    },
    {
      key: "dangling",
      label: t("settings.docker.rowDangling"),
      value: `${report.danglingOwned.length}`,
      reclaimable: null,
      reportOnly: false,
    },
    {
      key: "build_cache",
      label: t("settings.docker.rowBuildCache"),
      value: `${categoryCount("build_cache")}`,
      reclaimable: reclaimable("build_cache"),
      reportOnly: false,
    },
    {
      key: "volumes",
      label: t("settings.docker.rowVolumes"),
      value: `${categoryCount("volumes")}`,
      reclaimable: null,
      reportOnly: true,
    },
    {
      key: "networks",
      label: t("settings.docker.rowNetworks"),
      value: `${categoryCount("networks")}`,
      reclaimable: null,
      reportOnly: true,
    },
  ];
  const known = Object.values(inspect?.categories ?? {});
  const totalCount = known.reduce((sum, c) => sum + (c?.summary.count ?? 0), 0);
  const totalReclaimable = known.reduce((sum, c) => sum + (c?.summary.reclaimable_bytes ?? 0), 0);
  return { cards, totalCount, totalReclaimable };
});

async function onDockerCleanup() {
  const { confirm } = await import("@tauri-apps/plugin-dialog");
  const ok = await confirm(t("settings.docker.cleanupConfirm"));
  if (!ok) return;
  await store.runDockerCleanup();
}

async function onDockerRebuild() {
  await rebuild.open(manageImages.value.flatMap(row => row.name.split(", ")), undefined, store.loadDockerScan);
}
async function onImageRebuild(id: string, name: string) {
  await rebuild.open(name.split(", "), id, store.loadDockerScan);
}

/** b3 (反馈 #9): dedicated build-cache cleanup — never touches containers. */
async function onCacheCleanup() {
  const { confirm } = await import("@tauri-apps/plugin-dialog");
  const ok = await confirm(t("settings.docker.cacheCleanupConfirm"));
  if (!ok) return;
  await store.runCacheCleanup();
}

// --- v2.1.13 D-12: owned-resource management actions ------------------------
// Every action double-gates: a confirm dialog naming the resource, then the
// CLI's in-lock ownership re-verification (unverified refuses server-side).
const managementBusyLocal = ref(false);
type ManageRow = {
  id: string;
  name: string;
  retagName?: string;
  state?: string;
  ownership: string;
};

const manageContainers = computed<ManageRow[]>(() => {
  const r = store.dockerReport;
  if (!r || !r.dockerAvailable) return [];
  return [...r.containers.owned, ...r.containers.legacy_owned].map((row) => ({
    id: row.id,
    name: row.name,
    state: row.state === "running" || row.state === "stopped"
      ? row.state
      : "stopped",
    ownership: row.ownership,
  }));
});
const manageImages = computed<ManageRow[]>(() => {
  const r = store.dockerReport;
  if (!r || !r.dockerAvailable) return [];
  const byId = new Map<string, ManageRow>();
  for (const row of [...r.images.owned, ...r.images.legacy_owned]) {
    const existing = byId.get(row.id);
    if (!existing) {
      byId.set(row.id, {
        id: row.id,
        name: row.name,
        retagName: row.name,
        ownership: row.ownership,
      });
      continue;
    }
    // Docker lists each repo tag separately even when they point at the same
    // image ID. One physical image gets one management row; both refs remain
    // visible so the user can see where it came from.
    const refs = existing.name.split(", ");
    if (!refs.includes(row.name)) refs.push(row.name);
    existing.name = refs.join(", ");
  }
  return [...byId.values()];
});


async function onContainerAction(name: string, action: "start" | "stop" | "rm"): Promise<void> {
  if (managementBusyLocal.value) return;
  const key = action === "rm" ? "settings.docker.manage.rmConfirm" : "settings.docker.manage.stopConfirm";
  const ok = await confirm(t(key, { name }));
  if (!ok) return;
  managementBusyLocal.value = true;
  try {
    await store.containerAction(name, action);
  } finally {
    managementBusyLocal.value = false;
  }
}
async function onImageRm(id: string, name: string): Promise<void> {
  if (managementBusyLocal.value) return;
  const ok = await confirm(t("settings.docker.manage.imageRmConfirm", { name }));
  if (!ok) return;
  managementBusyLocal.value = true;
  try {
    await store.imageRm(id);
  } finally {
    managementBusyLocal.value = false;
  }
}
const imageRename = ref<{ id: string; refs: string[]; oldRef: string; value: string;
  targetKey: string; error: string | null } | null>(null);
watch(() => JSON.stringify(store.target), () => { imageRename.value = null; });
async function onImageTag(id: string, name: string): Promise<void> {
  if (managementBusyLocal.value || store.managementBusy) return;
  const refs = name.split(", ").filter(value => value.includes(":") && !value.includes("<none>") && !value.startsWith("sha256:"));
  const alphabet = "abcdefghijklmnopqrstuvwxyz0123456789";
  const suffix = Array.from(crypto.getRandomValues(new Uint8Array(8)), n => alphabet[n % alphabet.length]).join("");
  imageRename.value = { id, refs, oldRef: refs[0] ?? "", value: `super-claude:${suffix}`,
    targetKey: JSON.stringify(store.target), error: null };
  await nextTick();
  const input = document.querySelector<HTMLInputElement>("[data-testid='image-rename-input']");
  input?.focus(); input?.select();
}
async function submitImageRename(): Promise<void> {
  const request = imageRename.value;
  if (!request || managementBusyLocal.value || store.managementBusy) return;
  if (request.targetKey !== JSON.stringify(store.target)) { imageRename.value = null; return; }
  const reference = request.value.trim();
  const split = reference.lastIndexOf(":");
  if (split <= reference.lastIndexOf("/") || split <= 0 || split === reference.length - 1 || /\s/.test(reference)) {
    request.error = t("settings.docker.manage.imageRenameInvalid"); return;
  }
  request.error = null;
  managementBusyLocal.value = true;
  try {
    const error = await store.imageTag(request.id, reference.slice(0, split), reference.slice(split + 1), request.oldRef || undefined);
    if (imageRename.value !== request) return;
    if (error) request.error = error;
    else imageRename.value = null;
  } finally {
    managementBusyLocal.value = false;
  }
}

/** Confirm this exact verified download before launching the normal installer. */
async function onInstallUpdate() {
  if (confirmationPending.value) return;
  const target = update.captureInstallation();
  if (!target) return;
  confirmationPending.value = true;
  try {
    const ok = await confirm(t("settings.about.installConfirm"));
    if (ok && !disposed) await update.install(target);
  } catch (e) {
    if (!disposed) update.error = (e as { message?: string })?.message ?? String(e);
  } finally {
    confirmationPending.value = false;
  }
}

async function onReset() {
  const ok = await confirm(t("settings.resetConfirm"));
  if (!ok) return;
  await store.reset();
}

/** Stage 5 (A-ONB07): reopen the setup wizard. Marks onboarding in_progress
 *  at the environment step; the App.vue gate re-shows the overlay. */
async function reopenOnboarding() {
  const { useOnboardingStore } = await import("../../stores/onboarding");
  const onboarding = useOnboardingStore();
  // Resume at the environment step (the wizard's own step machine reads
  // this) and RAISE the manual overlay (v2.1.7 S3: the status patch alone
  // no longer opens anything).
  await onboarding.patch({ status: "in_progress", currentStep: "environment" });
  onboarding.openWizard();
  emit("close");
}
</script>

<template>
  <div class="settings-form">
    <!-- No header of its own, so the dirty/saved state lives here. -->
    <div class="tab-strip">
      <span class="spacer" />
      <span v-if="store.dirty" class="chip dirty">{{ t("settings.dirty") }}</span>
      <span v-if="savedFlash" class="chip saved">{{ t("settings.saved") }}</span>
    </div>

    <p v-if="store.corrupted" class="banner warn">
      {{ t("settings.corrupted") }}
    </p>
    <p v-if="store.readOnly" class="banner warn">
      {{ t("settings.readOnly") }}
    </p>
    <p v-if="store.error" class="banner err">
      {{ store.error }}
      <button class="link" :disabled="saving" @click="store.save()">{{ t("settings.retry") }}</button>
    </p>

    <!-- P2-5: VS Code-style — left nav (sections; dimmed when a search
         misses them) + right pane (the active section, or every matching
         section while searching). -->
    <div v-if="store.doc" class="settings-cols">
      <nav class="settings-nav" :aria-label="t('settings.navLabel')">
        <input
          v-model="query"
          class="nav-search"
          type="text"
          :placeholder="t('settings.searchPlaceholder')"
          :aria-label="t('settings.searchPlaceholder')"
        />
        <button
          v-for="g in GROUPS"
          :key="g"
          type="button"
          class="nav-item"
          :class="{
            active: !searching && activeGroup === g,
            dim: searching && !groupMatches(g),
          }"
          @click="pickGroup(g)"
        >{{ t(GROUP_KEY[g] ?? g) }}</button>
        <button type="button" class="nav-item" @click="emit('openNetwork')">
          {{ t("workspbar.networkUsage") }}
        </button>
      </nav>
      <div class="settings-pane">
      <template v-for="group in visibleGroups" :key="group">
        <h3 class="group">{{ t(GROUP_KEY[group] ?? group) }}</h3>

        <!-- ui section -->
        <template v-if="group === 'ui'">
          <div v-for="f in FIELDS.filter((x) => x.key.startsWith('ui.'))" :key="f.key" class="field">
            <label :for="f.key" class="label">{{ t(f.labelKey) }}</label>
            <select v-if="f.key === 'ui.language'" :id="f.key" v-model="ui.language" :disabled="store.readOnly">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.labelKey) }}</option>
            </select>
            <input v-else-if="f.key === 'ui.font_scale'" :id="f.key" v-model.number="ui.font_scale"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <span v-if="f.control === 'range'" class="val">{{ f.key === 'ui.font_scale' ? ui.font_scale.toFixed(2) : '' }}</span>
            <select v-else-if="f.key === 'ui.theme'" :id="f.key" v-model="ui.theme" :disabled="store.readOnly">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.labelKey) }}</option>
            </select>
            <select v-else-if="f.key === 'ui.default_tab_agent'" :id="f.key" v-model="ui.default_tab_agent" :disabled="store.readOnly">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.labelKey) }}</option>
            </select>
            <input v-else-if="f.key === 'ui.explorer_ignore'" :id="f.key" v-model="explorerIgnoreText"
              type="text" :disabled="store.readOnly" />
            <span class="effect">{{ t(EFFECT_KEY[f.effect]) }}</span>
            <span v-if="f.helpKey" class="help">{{ t(f.helpKey) }}</span>
            <span v-if="issuesByField[f.key]" class="err-text">{{ issuesByField[f.key] }}</span>
          </div>
        </template>

        <!-- terminal section -->
        <template v-else-if="group === 'terminal'">
          <div v-for="f in FIELDS.filter((x) => x.key.startsWith('terminal.'))" :key="f.key" class="field">
            <label :for="f.key" class="label">{{ t(f.labelKey) }}</label>
            <input v-if="f.control === 'text'" :id="f.key" v-model="terminal.font_family" type="text" :disabled="store.readOnly" />
            <input v-else-if="f.key === 'terminal.font_size'" :id="f.key" v-model.number="terminal.font_size"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <input v-else-if="f.key === 'terminal.line_height'" :id="f.key" v-model.number="terminal.line_height"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <input v-else-if="f.key === 'terminal.letter_spacing'" :id="f.key" v-model.number="terminal.letter_spacing"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <input v-else-if="f.key === 'terminal.scrollback'" :id="f.key" v-model.number="terminal.scrollback"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <select v-else-if="f.key === 'terminal.renderer'" :id="f.key" v-model="terminal.renderer" :disabled="store.readOnly">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.labelKey) }}</option>
            </select>
            <input v-else-if="f.key === 'terminal.smooth_scroll_duration'" :id="f.key" v-model.number="terminal.smooth_scroll_duration"
              type="range" :min="f.min" :max="f.max" :step="f.step" :disabled="store.readOnly" />
            <span v-if="f.control === 'range'" class="val">{{
              f.key === 'terminal.font_size' ? terminal.font_size + 'px'
              : f.key === 'terminal.line_height' ? terminal.line_height.toFixed(2)
              : f.key === 'terminal.letter_spacing' ? terminal.letter_spacing
              : f.key === 'terminal.scrollback' ? terminal.scrollback
              : f.key === 'terminal.smooth_scroll_duration' ? terminal.smooth_scroll_duration + 'ms'
              : ''
            }}</span>
            <span class="effect">{{ t(EFFECT_KEY[f.effect]) }}</span>
            <span v-if="f.helpKey" class="help">{{ t(f.helpKey) }}</span>
            <span v-if="issuesByField[f.key]" class="err-text">{{ issuesByField[f.key] }}</span>
          </div>
        </template>

        <!-- window section -->
        <template v-else-if="group === 'window'">
          <div v-for="f in FIELDS.filter((x) => x.key.startsWith('window.'))" :key="f.key" class="field">
            <label :for="f.key" class="label">{{ t(f.labelKey) }}</label>
            <input v-if="f.key === 'window.remember_geometry'" :id="f.key" v-model="windowS.remember_geometry" type="checkbox" :disabled="store.readOnly" />
            <select v-else-if="f.key === 'window.close_behavior'" :id="f.key" v-model="windowS.close_behavior" :disabled="store.readOnly">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.labelKey) }}</option>
            </select>
            <span class="effect">{{ t(EFFECT_KEY[f.effect]) }}</span>
            <span v-if="issuesByField[f.key]" class="err-text">{{ issuesByField[f.key] }}</span>
          </div>
          <p v-if="store.doc.window.geometry" class="note">
            {{ t("settings.window.geometryNote", { x: store.doc.window.geometry.x, y: store.doc.window.geometry.y, w: store.doc.window.geometry.width, h: store.doc.window.geometry.height, max: store.doc.window.geometry.maximized ? t("settings.window.geometryMaximized") : "" }) }}
            {{ store.doc.window.geometry.width }}×{{ store.doc.window.geometry.height }}
            {{ store.doc.window.geometry.maximized ? "" : "" }}
          </p>
        </template>

        <!-- R4b: remote machines — the targets the Workbench can drive. -->
        <template v-else-if="group === 'machines'">
          <p class="help">{{ t("settings.machines.hint") }}</p>
          <!-- Column header: placeholders vanish once a row is filled, so the
               fields need standing labels (the port column has no placeholder
               at all when empty — hand-test 2026-09-15: "第4个空是什么?"). -->
          <div v-if="machines.length" class="machine-head">
            <span>{{ t("settings.machines.colName") }}</span>
            <span>{{ t("settings.machines.colHost") }}</span>
            <span>{{ t("settings.machines.colUser") }}</span>
            <span>{{ t("settings.machines.colPort") }}</span>
            <span>{{ t("settings.machines.colKey") }}</span>
          </div>
          <div v-for="(row, i) in machines" :key="i" class="field machine-row">
            <input v-model.trim="row.name" class="m-name" :placeholder="t('settings.machines.namePh')" :disabled="store.readOnly" />
            <input v-model.trim="row.host" class="m-host" :placeholder="t('settings.machines.hostPh')" :disabled="store.readOnly" />
            <input v-model.trim="row.user" class="m-user" :placeholder="t('settings.machines.userPh')" :disabled="store.readOnly" />
            <input v-model.number="row.port" type="number" min="1" max="65535" class="m-port" :placeholder="t('settings.machines.portPh')" :disabled="store.readOnly" />
            <input v-model.trim="row.keyPath" class="m-key mono-input" :placeholder="t('settings.machines.keyPh')" :disabled="store.readOnly" />
            <button class="ht-del" :disabled="store.readOnly" :title="t('settings.machines.remove')" @click="machines.splice(i, 1)">×</button>
          </div>
          <div class="field">
            <button :disabled="store.readOnly" @click="machines.push({ name: '', host: '' })">
              ＋ {{ t("settings.machines.add") }}
            </button>
          </div>
          <p class="note">{{ t("settings.machines.note") }}</p>
          <!-- Key-auth-only is a hard ruling (D-7, BatchMode=yes): without
               this note a password-auth user just sees "Permission denied"
               with no clue why no prompt ever appeared. -->
          <p class="note">{{ t("settings.machines.authNote") }}</p>
          <!-- v2.1.13 remote CLI pairing: per-machine soft version probe.
               Compares the remote serve banner's cli_version against the
               local pinned CLI (never the Workbench version). -->
          <div v-if="store.doc?.remoteMachines?.length" class="machine-versions">
            <p class="help">{{ t("settings.machines.versionTitle") }}</p>
            <div
              v-for="m in store.doc.remoteMachines"
              :key="'mv-' + m.name"
              class="field machine-version-row"
            >
              <span class="mv-name">{{ m.name }}</span>
              <span v-if="store.remoteVersions[m.name]" class="mv-detail">
                {{ t("settings.machines.versionDetail", {
                  remote: store.remoteVersions[m.name].remoteVersion || "?",
                  local: store.remoteVersions[m.name].localVersion || "?",
                }) }}
                <b v-if="store.remoteVersions[m.name].verdict === 'behind'" class="mv-behind">
                  {{ t("settings.machines.needsUpdate") }}
                </b>
                <span v-else-if="store.remoteVersions[m.name].verdict === 'equal'">
                  {{ t("settings.machines.upToDate") }}
                </span>
                <span v-else-if="store.remoteVersions[m.name].verdict === 'ahead'">
                  {{ t("settings.machines.ahead") }}
                </span>
                <span v-else>{{ t("settings.machines.versionUnknown") }}</span>
              </span>
              <span v-else class="mv-detail mv-muted">{{ t("settings.machines.notChecked") }}</span>
              <button
                class="ui-button"
                :disabled="!!store.versionBusy[m.name]"
                @click="onCheckVersion(m.name)"
              >{{ t("settings.machines.check") }}</button>
              <template v-if="store.remoteVersions[m.name]?.verdict === 'behind'">
                <code class="mv-cmd">{{ upgradeCmd }}</code>
                <button class="ui-button" @click="onCopyUpgradeCmd()">
                  {{ t("settings.machines.copyCmd") }}
                </button>
              </template>
            </div>
          </div>
        </template>

        <!-- PERF P8 (D-13): performance / low-spec mode. lowSpec gates the
             container --memory/--cpus budget (new containers only); the
             .wslconfig merge keeps user keys and only runs on confirmation. -->
        <template v-else-if="group === 'performance'">
          <p class="help">{{ t("settings.perf.hint") }}</p>
          <p v-if="lowSpecRamText" class="note">{{ lowSpecRamText }}</p>
          <div class="field">
            <label class="check-row">
              <input
                v-model="perfLowSpec"
                type="checkbox"
                :disabled="store.readOnly"
              />
              <span>{{ t("settings.perf.lowSpec") }}</span>
            </label>
          </div>
          <template v-if="perfLowSpec">
            <div class="field">
              <label class="label">{{ t("settings.perf.memory") }}</label>
              <input v-model.trim="perfMemory" class="mono-input" :disabled="store.readOnly" />
            </div>
            <div class="field">
              <label class="label">{{ t("settings.perf.cpus") }}</label>
              <input
                v-model.number="perfCpus"
                type="number"
                min="0.5"
                max="8"
                step="0.5"
                :disabled="store.readOnly"
              />
            </div>
            <div class="field">
              <button :disabled="store.readOnly" @click="onWslconfig">
                {{ t("settings.perf.wslBtn") }}
              </button>
            </div>
            <p class="note">{{ t("settings.perf.wslNote") }}</p>
            <p v-if="wslMsg" class="note">{{ wslMsg }}</p>
          </template>
          <p class="note">{{ t("settings.perf.note") }}</p>
        </template>

        <!-- O7 (D-11): disk & cache card — df summary + until-filtered prune.
             NOT a settings document field: live ops via the settings store. -->
        <template v-else-if="group === 'disk'">
          <p class="help">{{ t("settings.disk.hint") }}</p>
          <p v-if="store.dockerError" class="err-text">{{ store.dockerError }}</p>
          <div class="field">
            <button
              :disabled="store.dockerBusy"
              :title="t('settings.docker.scanTip')"
              @click="store.scanDockerResources()"
            >
              {{ store.dockerBusy ? t("settings.docker.scanning") : t("settings.docker.scan") }}
            </button>
            <button
              class="danger"
              :disabled="store.dockerBusy || !store.dockerReport"
              :title="t('settings.docker.cleanupTip')"
              @click="onDockerCleanup"
            >{{ t("settings.docker.cleanup") }}</button>
            <!-- b3 (反馈 #9): 原重建位置改为专用构建缓存清理；重建右移 -->
            <button
              :disabled="store.dockerBusy || !store.dockerReport"
              :title="t('settings.docker.cacheCleanupTip')"
              data-testid="cache-cleanup-button"
              @click="onCacheCleanup"
            >{{ t("settings.docker.cacheCleanup") }}</button>
            <button
              :disabled="rebuild.busy || !manageImages.length || store.target?.kind === 'remote'"
              :title="store.target?.kind === 'remote' ? t('imageRebuild.localOnly') : t('settings.docker.rebuildTip')"
              @click="onDockerRebuild"
            >{{ rebuild.busy ? t("settings.docker.rebuilding") : t("settings.docker.rebuild") }}</button>
            <button :disabled="dockerResetOpening || store.target?.kind === 'remote'" :aria-expanded="showDockerReset"
                    data-testid="docker-reset-button" @click="onDockerReset">{{ t("settings.docker.reset") }}</button>
          </div>
          <p v-if="showDockerReset" class="note" role="status">{{ t("settings.docker.resetSteps") }}</p>
          <p v-if="dockerResetError" class="err-text" role="alert">{{ t("settings.docker.resetFailed") }}: {{ dockerResetError }}</p>

          <template v-if="store.dockerReport">
            <p v-if="!store.dockerReport.dockerAvailable" class="note">
              {{ t("settings.docker.unavailable") }}
            </p>
            <template v-else>
              <div v-if="dockerResourceSummary" class="docker-resource-summary" data-testid="docker-resource-summary">
                <div class="docker-summary-card docker-summary-total" data-testid="docker-summary-card">
                  <span class="ds-label">{{ t("settings.docker.totalCard") }}</span>
                  <span class="ds-value">{{ dockerResourceSummary.totalCount }}</span>
                  <span class="ds-sub">{{ t("settings.disk.reclaimable", { c: "", n: formatBytes(dockerResourceSummary.totalReclaimable) }) }}</span>
                </div>
                <div
                  v-for="card in dockerResourceSummary.cards"
                  :key="card.key"
                  class="docker-summary-card"
                  data-testid="docker-summary-card"
                >
                  <span class="ds-label">
                    {{ card.label }}
                    <em v-if="card.reportOnly">{{ t("settings.docker.reportOnly") }}</em>
                  </span>
                  <span class="ds-value">{{ card.value }}</span>
                  <span v-if="card.reclaimable !== null" class="ds-sub">{{ formatBytes(card.reclaimable) }}</span>
                </div>
              </div>
              <div v-if="manageContainers.length" class="manage-list">
                <p class="manage-title">{{ t("settings.docker.manage.containers") }}</p>
                <div class="manage-thead">
                  <span>{{ t("settings.docker.manage.colResource") }}</span>
                  <span>{{ t("settings.docker.manage.colState") }}</span>
                  <span>{{ t("settings.docker.manage.colActions") }}</span>
                </div>
                <div v-for="row in manageContainers" :key="row.id + row.name" class="manage-row">
                  <span class="mr-name" :title="row.id">{{ row.name }}</span>
                  <span class="mr-state">{{ row.state === "running" ? t("settings.docker.manage.stateRunning") : t("settings.docker.manage.stateStopped") }}</span>
                  <span class="mr-actions">
                    <button v-if="row.state === 'running'" class="ui-button" :disabled="store.managementBusy !== null" @click="onContainerAction(row.name, 'stop')">{{ t("settings.docker.manage.stop") }}</button>
                    <template v-else>
                      <button class="ui-button" :disabled="store.managementBusy !== null" @click="onContainerAction(row.name, 'start')">{{ t("settings.docker.manage.start") }}</button>
                      <button class="danger" :disabled="store.managementBusy !== null" @click="onContainerAction(row.name, 'rm')">{{ t("settings.docker.manage.rm") }}</button>
                    </template>
                  </span>
                </div>
              </div>
              <div v-if="manageImages.length" class="manage-list">
                <p class="manage-title">{{ t("settings.docker.manage.images") }}</p>
                <div class="manage-thead">
                  <span>{{ t("settings.docker.manage.colResource") }}</span>
                  <span>{{ t("settings.docker.manage.colActions") }}</span>
                </div>
                <div v-for="row in manageImages" :key="row.id + row.name" class="manage-row">
                  <span class="mr-name" :title="row.id">{{ row.name }}</span>
                  <span class="mr-state">—</span>
                  <span class="mr-actions">
                    <button class="danger" :disabled="store.managementBusy !== null" @click="onImageRm(row.id, row.name)">{{ t("settings.docker.manage.rm") }}</button>
                    <button class="ui-button" :disabled="store.managementBusy !== null" @click="onImageTag(row.id, row.name)">{{ t("settings.docker.manage.retag") }}</button>
                    <button class="ui-button" :disabled="rebuild.busy || store.managementBusy !== null || store.target?.kind === 'remote'"
                      :title="t('imageRebuild.localOnly')" @click="onImageRebuild(row.id, row.name)">{{ t("imageRebuild.rowAction") }}</button>
                  </span>
                  <form v-if="imageRename?.id === row.id" class="image-rename-form" data-testid="image-rename-form"
                    @submit.prevent="submitImageRename" @keydown.esc.prevent="!managementBusyLocal && (imageRename = null)">
                    <label v-if="imageRename.refs.length">{{ t("settings.docker.manage.imageRenameSource") }}
                      <select v-model="imageRename.oldRef" :disabled="managementBusyLocal" data-testid="image-rename-source">
                        <option v-for="reference in imageRename.refs" :key="reference" :value="reference">{{ reference }}</option>
                      </select>
                    </label>
                    <label>{{ t("settings.docker.manage.imageRenameTarget") }}
                      <input v-model="imageRename.value" data-testid="image-rename-input" :disabled="managementBusyLocal" autocomplete="off" spellcheck="false" />
                    </label>
                    <p class="help">{{ t("settings.docker.manage.imageRenameHint") }}</p>
                    <p v-if="imageRename.error" role="alert" class="image-rename-error">{{ imageRename.error }}</p>
                    <div class="mr-actions">
                      <button type="button" class="ui-button" :disabled="managementBusyLocal" @click="imageRename = null">{{ t("common.cancel") }}</button>
                      <button type="submit" class="ui-button" :disabled="managementBusyLocal || store.managementBusy !== null">{{ t("settings.docker.manage.retag") }}</button>
                    </div>
                  </form>
                </div>
              </div>
            </template>
          </template>
          <p v-for="(line, i) in store.dockerLog" :key="i" class="note">{{ line }}</p>
          <p class="note">{{ t("settings.docker.rebuildNote") }}</p>
        </template>

        <!-- A7 (0.1.0, D-8 自研): about + self-update. -->
        <template v-else-if="group === 'about'">
          <p class="help">{{ t("settings.about.hint") }}</p>
          <p v-if="!supportsInstaller" class="note">{{ t("settings.about.manualInstall") }}</p>
          <div class="field disk-row">
            <span class="label">{{ t("settings.about.workbenchCurrent") }}</span>
            <span class="val">{{ update.info?.current ?? t("settings.about.unknown") }}</span>
          </div>
          <div v-if="update.info?.cliCurrent" class="field disk-row">
            <span class="label">{{ t("settings.about.cliCurrent") }}</span>
            <span class="val">{{ update.info.cliCurrent }}</span>
          </div>
          <p v-if="update.error" class="err-text">{{ update.error }}</p>
          <template v-if="update.info">
            <div v-if="update.info.latest" class="field disk-row">
              <span class="label">{{ t("settings.about.workbenchLatest") }}</span>
              <span class="val">{{ update.info.latest }}</span>
            </div>
            <div v-if="update.info.cliLatest" class="field disk-row">
              <span class="label">{{ t("settings.about.cliLatest") }}</span>
              <span class="val">{{ update.info.cliLatest }}</span>
            </div>
            <p class="note">{{ t("settings.about.updateTogether") }}</p>
            <p v-if="update.info.note" class="note">{{ update.info.note }}</p>
            <p v-if="update.status === 'none'" class="note">{{ t("settings.about.upToDate") }}</p>
            <template v-if="supportsInstaller && (update.status === 'available' || update.status === 'downloading')">
              <div class="field">
                <button class="primary" :disabled="update.status === 'downloading'" @click="update.download()">
                  {{ update.status === "downloading" ? t("settings.about.downloading") : t("settings.about.download") }}
                </button>
              </div>
              <!-- b13: human-readable progress + a visual bar (raw bytes
                   read as noise for a 292MB payload). -->
              <div v-if="update.status === 'downloading'" class="dl-progress note">
                <div class="dl-bar">
                  <div class="dl-fill" :style="{ width: dlPercent + '%' }" />
                </div>
                <span>{{ fmtBytes(update.downloaded) }} / {{ fmtBytes(update.total) }}
                  ({{ dlPercent }}%)</span>
              </div>
            </template>
            <template v-if="supportsInstaller && update.status === 'ready'">
              <p class="note">{{ t("settings.about.ready", { sha: update.staged?.sha256.slice(0, 16) ?? "" }) }}</p>
              <div class="field">
                <button class="danger" :disabled="confirmationPending || update.launchPending" @click="onInstallUpdate">{{ t("settings.about.install") }}</button>
              </div>
            </template>
          </template>
          <div class="field">
            <button class="primary" :disabled="update.status === 'checking' || update.launchPending" @click="update.check()">
              {{ update.status === "checking" ? t("settings.about.checking") : update.info ? t("settings.about.checkAgain") : t("settings.about.check") }}
            </button>
          </div>
          <template v-if="supportsInstaller">
            <div class="field">
              <span class="label">{{ t("settings.proxy.name") }}</span>
              <span role="status">
                {{ t(`settings.proxy.${hostProxy?.phase ?? "unknown"}`) }}
                {{ hostProxy?.phase === "ready" ? hostProxy.version : "" }}
              </span>
              <button v-if="retryAvailable || hostProxy?.phase === 'disabled' || (hostProxy?.phase === 'blocked' && !hostProxy.recovery?.length)"
                      type="button" data-testid="enable-host-proxy" :disabled="proxyBusy"
                      @click="controlProxy('enableHostProxy')">
                {{ t(retryAvailable ? "settings.proxy.retry" : "settings.proxy.enable") }}
              </button>
              <button v-if="hostProxy?.phase === 'ready' || hostProxy?.phase === 'blocked'"
                      type="button" data-testid="disable-host-proxy" :disabled="proxyBusy"
                      @click="controlProxy('disableHostProxy')">
                {{ t("settings.proxy.disable") }}
              </button>
            </div>
            <p v-if="proxyImpactChanged" class="err-text" role="alert">{{ t("settings.proxy.impactChanged") }}</p>
            <div v-if="hostProxy?.phase === 'disabled' && hostProxy.impact" role="status" class="note proxy-scope">
              {{ t("settings.proxy.protected") }}
              <ul><li v-for="workspace in hostProxy.impact.workspaces" :key="workspace">{{ workspace }}</li></ul>
            </div>
            <p v-for="item in hostProxy?.recovery" :key="item.scope" class="proxy-scope" role="status">
              {{ item.scope }} · {{ t(`settings.proxy.${item.cause}`) }} ·
              {{ t(item.exhausted ? "settings.proxy.exhausted" : "settings.proxy.reconnecting") }}
              {{ item.attempt }}/5
            </p>
            <p v-if="hostProxy?.reason" class="err-text" role="alert">{{ hostProxy.reason }}</p>
            <div class="field">
              <button type="button" data-testid="check-host-proxy" :disabled="proxyChecking" @click="checkHostProxy">
                {{ t(proxyChecking ? "settings.about.checking" : "settings.about.proxyCheck") }}
              </button>
            </div>
            <p v-if="proxyNeedsRepair" class="err-text" role="alert">{{ t("settings.about.proxyRepair") }}</p>
            <p v-else-if="proxyVersion" class="note" role="status">{{ t("settings.about.proxyVerified", { version: proxyVersion }) }}</p>
          </template>
          <p class="note">{{ t("settings.about.sidecarNote") }}</p>
        </template>
      </template>
      </div>
    </div>
    <div v-else class="body">
      <p class="loading">{{ t("settings.loading") }}</p>
    </div>

    <footer class="foot">
      <button class="primary" :disabled="saving || store.readOnly || !store.loaded" @click="onSave">
        {{ saving ? t("settings.saving") : t("settings.save") }}
      </button>
      <button :disabled="saving || store.readOnly || !store.loaded" @click="onReset">{{ t("settings.reset") }}</button>
      <button :disabled="saving" @click="reopenOnboarding">{{ t("settings.reopenOnboarding") }}</button>
      <!-- Closing happens via the strip chip × / Ctrl+, (both revert unsaved
           edits) — no in-form Close button. -->
    </footer>
  </div>
</template>

<style scoped>
.image-rename-form { grid-column: 1 / -1; display: grid; gap: var(--space-2); min-width: 0; width: 100%; }
.image-rename-form label { display: grid; gap: var(--space-1); min-width: 0; }
.image-rename-form input, .image-rename-form select { width: 100%; min-width: 0; box-sizing: border-box; }
.image-rename-error { color: var(--error); overflow-wrap: anywhere; }
/* b13: download progress bar */
.dl-progress { display: flex; align-items: center; gap: var(--space-2); }
.dl-bar {
  flex: 1; height: 6px; border-radius: var(--radius-pill);
  background: var(--surface-3); overflow: hidden;
}
.dl-fill {
  height: 100%; border-radius: var(--radius-pill);
  background: var(--accent); transition: width var(--duration-fast) ease;
}
/* Fill the host (dialog panel / settings tab pane); the body grows and the
   sticky footer pins to the bottom when the content is short. */
.settings-form { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.tab-strip { display: flex; align-items: center; gap: 8px; padding: 8px 14px 0; }
.tab-strip .spacer { flex: 1; }
.chip { font-size: var(--font-xs); padding: 2px var(--space-2); border-radius: var(--radius-sm); }
.chip.dirty { background: var(--warn-bg); color: var(--warn-fg); }
.chip.saved { background: var(--success-bg); color: var(--success); }
.banner { margin: var(--space-2) var(--space-4) 0; padding: var(--space-1) var(--space-2); border-radius: var(--radius-sm); font-size: var(--font-sm); }
.banner.warn { background: var(--warn-bg); color: var(--warn-fg); }
.banner.err { background: var(--error-bg); color: var(--error-fg); }
.link { background: none; border: none; color: var(--info); padding: 0; margin-left: 8px; cursor: pointer; text-decoration: underline; }
/* P2-5: left nav + right pane. The nav rides sticky inside the floating
 * pane's scroll container so it stays reachable in long sections. */
.settings-cols { display: flex; gap: 12px; flex: 1; min-height: 0; align-items: stretch; }
.settings-nav {
  flex: none;
  width: 168px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 0;
  position: sticky;
  top: 0;
  align-self: flex-start;
  max-height: 100%;
  overflow-y: auto;
}
.nav-search {
  margin: 0 6px 6px;
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-sm); padding: 0 var(--space-2); font-size: var(--font-sm);
}
.nav-item {
  text-align: left; background: none; border: none; cursor: pointer;
  color: var(--text-2); font-size: var(--font-sm);
  padding: 6px 10px; border-radius: var(--radius-sm);
}
.nav-item:hover { background: var(--surface-hover); color: var(--text); }
.nav-item.active {
  background: none;
  color: var(--accent);
  font-weight: 600;
  box-shadow: inset 2px 0 0 var(--accent);
}
.nav-item.dim { opacity: 0.45; }
/* 手测 r2: styles.css's [role="dialog"] :focus paints the ring on plain
 * :focus (dialog keyboard-nav workaround) — clicked nav items kept a +2px
 * offset ring that OVERFLOWED the pane edge. Negative offset keeps the
 * ring (the workaround's intent) strictly inside the box. */
.settings-form :is(button, input, select):focus {
  outline-offset: -2px;
}
.settings-pane { flex: 1; min-width: 0; padding: 6px 14px 12px 0; }
.body { padding: 6px 14px 12px; flex: 1; }
.group { margin: 12px 0 4px; font-size: var(--font-sm); color: var(--text-faint); text-transform: uppercase; letter-spacing: 0.5px; }
.field { display: flex; align-items: center; gap: 8px; margin: 6px 0; flex-wrap: wrap; }
.label { width: 150px; font-size: var(--font-md); color: var(--text-2); }
input[type="text"], input[type="number"], select {
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-sm);
  padding: var(--space-1) var(--space-2); font-size: var(--font-md); flex: 1; min-width: 120px;
  box-sizing: border-box;
}
input[type="range"] {
  flex: 1; min-width: 120px; accent-color: var(--accent); cursor: pointer;
}
input:disabled, select:disabled { opacity: 0.5; }
.val {
  font-size: var(--font-sm); color: var(--info); min-width: 46px; text-align: right;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.effect { font-size: var(--font-xs); color: var(--text-muted); white-space: nowrap; }
.help { font-size: var(--font-xs); color: var(--text-faint); width: 100%; }
.err-text { font-size: var(--font-xs); color: var(--error); width: 100%; }
.proxy-scope { overflow-wrap: anywhere; }
.note { font-size: var(--font-xs); color: var(--text-faint); margin-top: 8px; }
.disk-row .label { color: var(--text-2); }
/* F2: host-tools whitelist rows */
.ht-del {
  min-width: 26px; min-height: 26px; padding: 0; flex: none;
}
.mono-input { font-family: var(--font-mono); font-size: var(--font-sm); }
/* F1: SSH profile rows. Grid (not flex) so the column header shares the
 * exact tracks — a flex header can't align with max-width'd inputs.
 * min-width:0 is required: the generic input rule's 120px min overflows
 * the 110/90/72 tracks, and there's no global border-box reset (the same
 * disease ModelMappingEditor's cat-row hit and documented). */
.machine-head { display: grid; grid-template-columns: 110px 160px 90px 72px 1fr; gap: 8px;
  align-items: center; margin: 6px 0 0; font-size: var(--font-xs); color: var(--text-faint); }
.machine-row { display: grid; grid-template-columns: 110px 160px 90px 72px 1fr 26px; gap: 8px; align-items: stretch; }
.machine-row input { box-sizing: border-box; min-width: 0; }
/* v2.1.13 remote CLI pairing rows */
.machine-versions { margin-top: 4px; }
.machine-version-row {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  font-size: var(--font-sm); color: var(--text-2);
}
.machine-version-row .mv-name { font-weight: 600; color: var(--text); min-width: 90px; }
.machine-version-row .mv-muted { color: var(--text-muted); }
.machine-version-row .mv-behind { color: var(--warn); }
.machine-version-row .mv-cmd {
  font-family: var(--font-mono); font-size: var(--font-sm);
  background: var(--surface-2, rgba(128, 128, 128, 0.12));
  padding: 2px 6px; border-radius: var(--radius-sm, 4px);
}
.m-host { font-family: var(--font-mono); font-size: var(--font-sm); }
.loading { color: var(--text-muted); font-size: var(--font-md); }
.foot {
  display: flex; gap: 8px; padding: 10px 14px; border-top: 1px solid var(--border);
  /* Sticky bottom so Save stays reachable when the parent scrolls (dialog
     panel and settings tab both scroll their content). */
  position: sticky; bottom: 0; z-index: 2; background: var(--surface);
}
button {
  display: inline-flex; align-items: center; justify-content: center;
  min-height: var(--control-h-sm);
  background: var(--surface-3); color: var(--text-2);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-sm);
  padding: 0 var(--space-3); font-size: var(--font-sm); cursor: pointer;
  transition: background-color var(--duration-normal) var(--ease), color var(--duration-normal) var(--ease);
}
button:hover:not(:disabled) { background: var(--surface-hover); color: var(--text); }
button:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: var(--focus-ring-offset); }
button:disabled { opacity: 0.45; cursor: default; }
button.primary { background: var(--accent); border-color: transparent; color: var(--accent-fg); font-weight: 600; }
button.primary:hover:not(:disabled) { background: var(--accent-hover); }
/* --- v2.1.13 D-9b: aligned inspection rows (hand-test redesign) --- */
.inspect-thead,
.inspect-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto 150px;
  gap: 10px; align-items: baseline; padding: 3px 4px;
  font-size: var(--font-xs);
}
.inspect-thead { color: var(--text-muted); border-bottom: 1px solid var(--border); }
.inspect-row:nth-child(odd) { background: var(--surface-hover, rgba(128, 128, 128, 0.06)); }
.inspect-row .ir-name {
  font-family: var(--font-mono); color: var(--text-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.inspect-row .ir-size { text-align: right; color: var(--text); white-space: nowrap; }
.inspect-row .ir-status { text-align: right; color: var(--text-muted); }
.inspect-more { margin-top: 4px; }

/* --- v2.1.13 D-12: management rows --- */
.manage-list { margin-top: 6px; }
.manage-thead,
.manage-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 8px; align-items: center; padding: 3px 4px; font-size: var(--font-xs);
}
.manage-thead { color: var(--text-muted); border-bottom: 1px solid var(--border); }
.manage-row .mr-name {
  font-family: var(--font-mono); color: var(--text-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.manage-row .mr-state { color: var(--text-muted); white-space: nowrap; }
.manage-row .mr-actions { display: flex; gap: 4px; }
.manage-title { margin: 6px 0 2px; font-size: var(--font-xs); color: var(--text-2); }
.manage-list + .manage-list { margin-top: 10px; }

.docker-resource-summary { display:grid; grid-template-columns:repeat(auto-fill, minmax(148px, 1fr)); gap:var(--space-1); padding:var(--space-2); border:var(--border-w) solid var(--border); border-radius:var(--radius-sm); background:var(--surface-2); }
.docker-summary-card { display:grid; gap:2px; padding:var(--space-2); border:var(--border-w) solid var(--border-2); border-radius:var(--radius-sm); background:var(--surface); min-width:0; }
.docker-summary-card .ds-label { font-size:var(--font-xs); color:var(--text-muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.docker-summary-card .ds-label em { font-style:normal; margin-left:4px; color:var(--text-faint); border:var(--border-w) solid var(--border-2); border-radius:999px; padding:0 4px; }
.docker-summary-card .ds-value { font-size:var(--font-lg); font-weight:600; color:var(--text); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.docker-summary-card .ds-sub { font-size:var(--font-xs); color:var(--text-faint); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.docker-summary-total { border-color:var(--accent); background:var(--surface-3); }
</style>
