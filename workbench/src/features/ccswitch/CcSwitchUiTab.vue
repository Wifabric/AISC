<script setup lang="ts">
/**
 * Stage 8e (CS-05/06): the cc-switch Provider UI tab.
 *
 * Renders the secret-free `aisc.cc-switch-provider/v1` snapshot for the
 * running runtime (claude|codex toggle), with the minimal management loop:
 * simple add (preset + key), custom add, edit (fields + optional key
 * rotation), delete (confirm). Secrets live ONLY in transient form refs —
 * submitted once via the stdin channel and cleared; nothing is persisted,
 * logged, or stored in browser storage (04 §Security, adapted to the Tauri
 * IPC channel per D8-13).
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { storeToRefs } from "pinia";
import { useI18n } from "vue-i18n";
import { confirm, message } from "@tauri-apps/plugin-dialog";
import { useRuntimeStore } from "../../stores/runtime";
import { useCcSwitchUiStore } from "../../stores/ccSwitchUi";
import { useToastStore } from "../../stores/toast";
import type { CcSwitchProvider, CcSwitchRequest, RoutingMode } from "../../types";

const props = withDefaults(defineProps<{ visible?: boolean }>(), { visible: true });

const { t } = useI18n();
const store = useRuntimeStore();
const toast = useToastStore();
// Layer contract (F-A01): all ipc fact commands live in the store.
const ui = useCcSwitchUiStore();
// storeToRefs keeps the reactive link (plain destructuring would break it).
import ProviderEditPage from "./ProviderEditPage.vue";
import ProviderCard from "./ProviderCard.vue";
import ModelRoutingSettings from "./ModelRoutingSettings.vue";
import LegacyCodexContext from "./LegacyCodexContext.vue";
import type { LegacyCodexSource, LegacyCodexChoice } from "../../stores/workspaceRuntime";
import { findLeaf } from "../../stores/paneTree";
import type { ModelRoutingSettings as RoutingSettings } from "../../lib/ipc";
const { agent, providers, loading, busyOp, error } = storeToRefs(ui);

// 误1 (#3): 启用 semantics follow the active mode. The routing panel owns the
// snapshot (mode + per-pool eligibility); it emits every refresh so the card
// click can branch without a second source of truth.
type RoutingPanel = {
  toggleCandidate: (id: string) => Promise<void>;
  reorder: (order: string[]) => Promise<void>;
};
const routingSettings = ref<RoutingSettings>();
const routingRef = ref<RoutingPanel | null>(null);
function onRoutingSettings(s: RoutingSettings | undefined): void {
  routingSettings.value = s;
}
async function resolveRoutingMode(): Promise<RoutingMode> {
  if (!routingSettings.value && store.runtimeId && store.workspace) {
    try {
      routingSettings.value = await ui.routing<RoutingSettings>(
        store.workspace, store.runtimeId, agent.value, { action: "get" });
    } catch {
      // Fall back to direct semantics when the snapshot is unavailable.
    }
  }
  return routingSettings.value?.mode ?? "direct";
}

// R10-2: card order is the routing/aggregate fallback chain. The snapshot's
// provider list is already in the backend's global order; dragging a card
// persists that order through the panel (the snapshot owner).
const dragId = ref<string | null>(null);
function onReorderStart(id: string): void {
  dragId.value = id;
}
function onReorderEnd(): void {
  dragId.value = null;
}
async function onReorderDrop(targetId: string): Promise<void> {
  const from = dragId.value;
  dragId.value = null;
  if (!from || from === targetId) return;
  const order = snapshotOrder();
  const fromIndex = order.indexOf(from);
  const targetIndex = order.indexOf(targetId);
  if (fromIndex < 0 || targetIndex < 0) return;
  order.splice(fromIndex, 1);
  // Moving down lands after the target; moving up lands before it.
  order.splice(order.indexOf(targetId) + (fromIndex < targetIndex ? 1 : 0), 0, from);
  await routingRef.value?.reorder(order);
}
async function moveCard(id: string, direction: -1 | 1): Promise<void> {
  const order = snapshotOrder();
  const index = order.indexOf(id);
  const swap = index + direction;
  if (index < 0 || swap < 0 || swap >= order.length) return;
  [order[index], order[swap]] = [order[swap]!, order[index]!];
  await routingRef.value?.reorder(order);
}

// PP (D-12): the dedicated editor view replaces the popover workflow.
// `undefined` = list view; `null` = add; a provider = edit.
const editTarget = ref<CcSwitchProvider | null | undefined>(undefined);
function openEditPage(p: CcSwitchProvider): void {
  editTarget.value = p;
}
function openAddPage(): void {
  editTarget.value = null;
}
function closeEditPage(): void {
  editTarget.value = undefined;
}
async function saveFromEditPage(
  request: CcSwitchRequest, editingId: string | null,
): Promise<void> {
  const ok = editingId
    ? await ui.edit(store.workspace, store.runtimeId, editingId, request)
    : await ui.add(store.workspace, store.runtimeId, request);
  if (ok) closeEditPage();
}
// O4 (D-11): scoping — mutating ops (add/edit/switch/delete) stay mutually
// exclusive; `fetch` is a read-only query and no longer freezes the panel.
const activating = ref(false);
const picker = shallowRef<{sources: LegacyCodexSource[]; destination: string; managedCount: number;
  resolve: (choice: LegacyCodexChoice | null) => void} | null>(null);
function finishChoice(choice: LegacyCodexChoice | null) {
  const pending = picker.value;
  picker.value = null;
  pending?.resolve(choice);
}
let viewGeneration = 0;
function invalidateView() {
  viewGeneration++;
  finishChoice(null);
}
watch(() => [store.workspace, store.runtimeId, agent.value, props.visible], invalidateView, { flush: "sync" });
onBeforeUnmount(invalidateView);
const mutating = computed(() => activating.value || (busyOp.value !== "" && busyOp.value !== "fetch"));
const hasLiveAgentPane = computed(() => store.tabs.some(tab =>
  Object.entries(tab.panes).some(([id, pane]) =>
    findLeaf(tab.tree, id)?.sessionType === agent.value &&
    ["starting", "running", "closing"].includes(pane.sessionState))));
const agentLabel = () => agent.value === "codex" ? "Codex" : "Claude Code";
/** D-20 subitems 1–3: any provider/connection-mode switch while this
 * agent has an open tab must ask the user to close it first. (The guard was
 * lost after 2.2.1; official-boundary crossings keep their dedicated
 * reconnect flow below.) */
async function blockSwitch(title?: string): Promise<boolean> {
  if (!hasLiveAgentPane.value) return false;
  await message(t("ccswitch.closeTabsBeforeProviderSwitch", { agent: agentLabel() }), {
    title: title || t("ccswitch.modelRouting"),
    kind: "warning",
  });
  return true;
}
async function canSwitchMode(): Promise<boolean> {
  return !(await blockSwitch());
}

// O4: an honest switch progress read-out — the op is one docker exec with no
// step events, so show a live elapsed counter instead of a fake stepper.
// 手测 r2: the progress card rides the GLOBAL toast (kind=progress, sticky,
// updated in place) so it lives in the SAME spot as the ✓ completion toast
// — one feedback surface, same position, same font-scale sizing.
let switchTimer: number | null = null;
let progressToastId: number | null = null;
watch(busyOp, (op) => {
  if (op === "switch" && switchTimer === null) {
    let elapsed = 0;
    progressToastId = toast.push(t("ccswitch.switching", { sec: elapsed }), {
      kind: "progress",
    });
    switchTimer = window.setInterval(() => {
      elapsed += 1;
      if (progressToastId !== null) {
        toast.update(progressToastId, t("ccswitch.switching", { sec: elapsed }));
      }
    }, 1000);
  } else if (op !== "switch" && switchTimer !== null) {
    window.clearInterval(switchTimer);
    switchTimer = null;
    if (progressToastId !== null) {
      toast.dismiss(progressToastId);
      progressToastId = null;
    }
  }
}, { immediate: true });
onBeforeUnmount(() => {
  if (switchTimer !== null) window.clearInterval(switchTimer);
  if (progressToastId !== null) toast.dismiss(progressToastId);
});

async function reload(): Promise<void> {
  if (!store.runtimeId || !store.workspace) return;
  await ui.list(store.workspace, store.runtimeId);
}

/** D-20 (2.2.0 #45): 刷新 on the official-direct route re-applies that row —
 * the adapter drops the local CLI login in place. The existing activate path
 * then reloads the provider status, whose login_required value drives the
 * EXISTING re-login guide (GuidePane reads providerStatuses[agent]). On a
 * third-party route 刷新 stays a plain, non-destructive list reload. */
async function refresh(): Promise<void> {
  if (!store.runtimeId || !store.workspace) return;
  const current = providers.value.find((p) => p.is_current && isOfficialProvider(p));
  if (current) {
    await activate(current, true);
    return;
  }
  await reload();
}
// D-20 subitem 4: the sidebar's single toolbar refresh (clockwise icon)
// drives this pane; the header's own refresh button is gone.
defineExpose({ refresh });

// KI-7②: the pane is kept alive (v-show) so mounts never re-run; refetch
// whenever it becomes visible again (e.g. returning from a bash tab where
// the user edited providers in the cc-switch TUI). Non-immediate: the
// initial load is owned by onMounted.
watch(
  () => props.visible,
  (now, was) => {
    if (now && was === false && !loading.value) void reload();
  },
);

function switchAgent(a: "claude" | "codex"): void {
  if (mutating.value || !store.runtimeId || !store.workspace) return;
  void ui.switchAgent(a, store.workspace, store.runtimeId);
}

// D-6.8: the preset ids are gone from the frontend — the template manifest
// (container-reported, codesome-led per D-6.2) feeds the add flow. The
// store holds a static fallback for old-image adapters.

function openAdd(): void {
  openAddPage();  // PP (D-12): dedicated page
}

// --- activate (IDEA-4 / PP r3 / R7): the dedicated 启用 button makes that
// Provider current; the official subscription uses the same path (moving to
// it cancels the active proxy). The current provider has no deactivate
// button — to stop it, enable another entry (user ruling).
/** IDEA-5 (5d): the newly-current row pulses once (visual feedback trio);
 * cleared after the keyframe so re-renders don't replay it. (The other two
 * legs — progress card and ✓ toast — ride the GLOBAL toast since 手测 r2.) */
const flashId = ref("");
let rowFlashTimer: number | null = null;

async function activate(p: CcSwitchProvider, refreshOfficial = false): Promise<void> {
  if (mutating.value) return;
  // 误1 (#3): SPEC Q5b — 直连 = set the unique current; routing/aggregate =
  // toggle this Provider's candidate-pool membership, never cc-switch current.
  // The header 刷新 path (D-20) must stay on the direct activate.
  if (!refreshOfficial) {
    const selectedAgent = agent.value;
    const mode = await resolveRoutingMode();
    if (selectedAgent !== agent.value) return;
    if (mode !== "direct") {
      if (await blockSwitch(p.name || p.id)) return;
      activating.value = true;
      try {
        await routingRef.value?.toggleCandidate(p.id);
      } finally {
        activating.value = false;
      }
      return;
    }
  }
  activating.value = true;
  try {
    await activateSelected(p, refreshOfficial);
  } finally {
    activating.value = false;
  }
}

async function activateSelected(p: CcSwitchProvider, refreshOfficial: boolean): Promise<void> {
  const ws = store.workspace;
  const rt = store.runtimeId;
  const selectedAgent = agent.value;
  const view = viewGeneration;
  const sameView = () => view === viewGeneration && ws === store.workspace && rt === store.runtimeId && selectedAgent === agent.value;
  const direct = isOfficialProvider(p);
  const crossing = direct
    ? !p.is_current
    : providers.value.some((x) => x.is_current && isOfficialProvider(x));
  const reconnect = crossing && hasLiveAgentPane.value;
  if (hasLiveAgentPane.value && !direct && !crossing &&
      !refreshOfficial && await blockSwitch(p.name || p.id)) {
    return;
  }
  if (hasLiveAgentPane.value && (crossing || refreshOfficial) && !reconnect) {
    // Crossing the native login boundary changes the CLI transport at startup.
    await message(t("ccswitch.closeTabsBeforeSwitch", { agent: agent.value === "codex" ? "Codex" : "Claude Code" }), {
      title: p.name || p.id,
      kind: "warning",
    });
    return;
  }
  let target = p.id;
  const confirmManaged = () => confirm(t("ccswitch.reconnectAgent", {
    agent: selectedAgent === "codex" ? "Codex" : "Claude Code",
  }));
  const inspectLegacy = selectedAgent === "codex" && reconnect && !direct;
  if (reconnect && !inspectLegacy && !await confirmManaged()) return;
  if (direct) {
    // Enabling the official subscription cancels the active proxy (IDEA-4
    // round 3 semantics). The current official row is idempotent like any
    // current card; only the header 刷新 re-applies it (D-20).
    const current = providers.value.find((x) => x.is_current);
    if (current && !p.is_current && !reconnect) {
      const ok = await confirm(
        t("ccswitch.cancelProxyConfirm", { name: current.name || current.id }));
      if (!ok) return;
    }
    // Only an explicit refresh may reset a native login. A stale list during
    // reconnect must not turn a normal switch into a credential reset.
    target = reconnect ? `${selectedAgent}-official`
      : p.is_current && !refreshOfficial ? p.id : "official";
  } else if (!p.has_api_key) {
    const go = await confirm(t("ccswitch.noKeyConfirm", { name: p.name || p.id }));
    if (!go) return;
  }
  if (!sameView()) return;
  if (!reconnect && hasLiveAgentPane.value && (crossing || refreshOfficial)) return;
  const change = () => sameView()
    ? ui.activate(ws, rt, target, sameView) : Promise.resolve(false);
  const legacySwitch = inspectLegacy ? {
    provider: target, current: sameView, confirmManaged,
    choose: async (sources: LegacyCodexSource[], managedCount: number) => {
      if (!sameView()) return null;
      const choice = await new Promise<LegacyCodexChoice | null>(resolve => {
        picker.value = { sources, destination: p.name || p.id, managedCount, resolve };
      });
      if (!choice || !sameView()) return null;
      // The destination or the current route may have changed while the user read history.
      if (!await ui.verifyLegacyDestination(ws, rt,
        providers.value.find(isOfficialProvider)?.id, p) || !sameView()) {
        throw new Error(t("ccswitch.newStale"));
      }
      return choice;
    },
  } : undefined;
  let ok: boolean;
  try {
    ok = direct || crossing
      ? await store.switchAgentConnection(selectedAgent, change, Boolean(reconnect), legacySwitch)
      : await change();
  } catch (err) {
    if (sameView()) await message((err as {message?: string})?.message ?? String(err), { kind: "warning" });
    return;
  }
  if (ok && sameView()) {
    const name = p.name || p.id;
    // 手测 r5#3: hot-swap is invisible in the CLI (it displays its startup
    // model forever) — say what requests actually run on now.
    const cur = ui.providers.find((x) => x.is_current);
    const env = cur?.role_env ?? {};
    const model = cur
      ? (env.ANTHROPIC_MODEL || env.ANTHROPIC_DEFAULT_OPUS_MODEL || cur.model || "")
      : "";
    toast.success(model
      ? t("ccswitch.switchedToModel", { name, model })
      : t("ccswitch.switchedTo", { name }));
    flashId.value = p.id;
    if (rowFlashTimer !== null) window.clearTimeout(rowFlashTimer);
    rowFlashTimer = window.setTimeout(() => (flashId.value = ""), 1300);
    // Sidebar G-12 cache follows the live switch (both agents are valid).
    void store.loadProviderStatus(agent.value);
  }
}

// --- delete ---
async function remove(p: CcSwitchProvider): Promise<void> {
  const ok = await confirm(t("ccswitch.deleteConfirm", { id: p.id }));
  if (!ok) return;
  await ui.remove(store.workspace, store.runtimeId, p.id);
}

const hasRuntime = computed(() => Boolean(store.runtimeId && store.workspace));

// Older images can expose the upstream's automatic "default" import alongside
// the canonical official row. Only collapse a bare, uncustomized placeholder —
// and only for Claude: a Codex "default" can be a real relay with no display
// URL, which must stay a card of its own.
function isBareDefaultRow(p: CcSwitchProvider): boolean {
  return p.id === "default" && (!p.name || p.name.toLowerCase() === "default") &&
    !p.base_url && !p.model && !p.has_api_key && !p.notes && !p.website_url &&
    !p.icon && !p.model_catalog?.length && !Object.keys(p.role_env ?? {}).length;
}
const canonicalOfficial = computed(() => providers.value.find(p =>
  p.id === `${agent.value}-official` && (agent.value === "codex" || !p.base_url)));
const legacyOfficial = computed(() => {
  if (agent.value === "codex" && canonicalOfficial.value) return undefined;
  return providers.value.find(isBareDefaultRow);
});
/** The native official subscription row — same card, same activation path. */
function isOfficialProvider(p: CcSwitchProvider): boolean {
  return p.id === `${agent.value}-official` || p === legacyOfficial.value;
}
/** b9's routing snapshot carries the authoritative official bit; the legacy
 * alias detection above stays for rows the snapshot omits. */
function isOfficialRow(p: CcSwitchProvider): boolean {
  return isOfficialProvider(p) ||
    Boolean(routingSettings.value?.providers.find((x) => x.id === p.id)?.official);
}
// R10-2: one traversal over the routing snapshot feeds the display order,
// the id→index sort key and the fallback rank (enabled rows only).
const snapshotMeta = computed(() => {
  const order: string[] = [];
  const index = new Map<string, number>();
  const ranks = new Map<string, number>();
  let rank = 0;
  for (const p of routingSettings.value?.providers ?? []) {
    index.set(p.id, order.length);
    order.push(p.id);
    if (p.enabled) ranks.set(p.id, ++rank);
  }
  return { order, index, ranks };
});
/** A copy so drag handlers can splice without mutating the snapshot. */
function snapshotOrder(): string[] {
  return [...snapshotMeta.value.order];
}
const displayProviders = computed(() => {
  const legacy = legacyOfficial.value;
  const canonical = canonicalOfficial.value;
  const base = (!legacy || !canonical)
    ? providers.value
    // One native account: the legacy alias yields to the canonical row. Keep
    // the current marker on the surviving card so direct mode still shows it.
    : providers.value.filter(p => p !== legacy)
      .map(p => p === canonical && legacy.is_current ? { ...p, is_current: true } : p);
  // R10-2: the routing snapshot is the single source of truth for order —
  // the backend returns its providers in the global fallback order. The
  // store's first-seen `orderSeq` no longer decides the fallback chain.
  if (!snapshotMeta.value.index.size) return base;
  return [...base].sort((a, b) =>
    (snapshotMeta.value.index.get(a.id) ?? Number.MAX_SAFE_INTEGER)
    - (snapshotMeta.value.index.get(b.id) ?? Number.MAX_SAFE_INTEGER));
});
// R10-1: the list highlight follows the active connection mode. Direct marks
// the unique current row; routing/aggregate mark candidate-pool membership
// and the fallback rank (= card order). Purely presentational.
const routingMode = computed<RoutingMode>(
  () => routingSettings.value?.mode ?? "direct");
// The official credentials are still native CLI files (cc-switch hosting is a
// tracked prerequisite): the row can be activated like any Provider, but its
// delete would drop the login row and Claude's edit would run the generic
// delete→re-add dance. Expose only the operations the backend supports today.
function canEdit(p: CcSwitchProvider): boolean {
  return !isOfficialProvider(p) || p.id === "codex-official" || p.id === "claude-official";
}
function canRemove(p: CcSwitchProvider): boolean {
  return !isOfficialProvider(p);
}

onMounted(() => {
  if (hasRuntime.value) {
    void reload();
    void ui.loadTemplates(store.workspace, store.runtimeId);
    // b9 (#3 round 3): one retry on runtimeId change wasn't enough — the
    // container can still be mid-boot at that instant. While settled on the
    // fallback list, retry with bounded backoff (cap 5).
    let templateRetries = 0;
    watch(() => ui.templatesSource, (v) => {
      if (v === "fallback" && templateRetries < 5 && store.runtimeId) {
        const delay = [1500, 3000, 6000, 10000, 15000][templateRetries] ?? 15000;
        templateRetries += 1;
        window.setTimeout(() => {
          if (ui.templatesSource === "fallback" && store.runtimeId) {
            void ui.loadTemplates(store.workspace, store.runtimeId);
          }
        }, delay);
      }
    });
  }
});
onBeforeUnmount(() => {
  if (rowFlashTimer !== null) window.clearTimeout(rowFlashTimer);
});
</script>

<template>
  <section class="ccswitch-tab">
    <!-- PP (D-12): the dedicated editor replaces the whole pane while open. -->
    <LegacyCodexContext v-if="picker" :sources="picker.sources" :destination="picker.destination"
      :managed-count="picker.managedCount" @done="finishChoice" />
    <ProviderEditPage
      v-else-if="editTarget !== undefined"
      :agent="agent"
      :provider="editTarget"
      :templates="ui.templates"
      :busy="busyOp === 'add' || busyOp === 'edit'"
      :busy-op="busyOp"
      @save="saveFromEditPage"
      @back="closeEditPage"
    />
    <template v-else>
    <header class="head">
      <div class="agent-toggle" role="tablist">
        <button
          v-for="a in (['claude', 'codex'] as const)"
          :key="a"
          role="tab"
          :disabled="mutating"
          :aria-selected="agent === a"
          :class="{ active: agent === a }"
          :title="t(`tabbar.menu.${a}`)"
          :aria-label="t(`tabbar.menu.${a}`)"
          @click="switchAgent(a)"
        >
          <!-- PP r2 (user ruling): brand icons instead of text pills,
               mirroring the cc-switch desktop toggle. -->
          <svg v-if="a === 'claude'" viewBox="0 0 24 24" width="16" height="16"
               aria-hidden="true" role="img">
            <g stroke="#D97757" stroke-width="2.4" stroke-linecap="round">
              <line x1="12" y1="2.5" x2="12" y2="21.5" />
              <line x1="7.25" y1="3.77" x2="16.75" y2="20.23" />
              <line x1="3.77" y1="7.25" x2="20.23" y2="16.75" />
              <line x1="2.5" y1="12" x2="21.5" y2="12" />
              <line x1="3.77" y1="16.75" x2="20.23" y2="7.25" />
              <line x1="7.25" y1="20.23" x2="16.75" y2="3.77" />
            </g>
          </svg>
          <svg v-else viewBox="0 0 24 24" width="16" height="16" fill="currentColor"
               aria-hidden="true" role="img">
            <path d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.8956zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997z" />
          </svg>
        </button>
      </div>
      <span class="spacer" />
      <button class="primary" :disabled="!hasRuntime || mutating" @click="openAdd">
        {{ t("ccswitch.add") }}
      </button>
    </header>

    <ModelRoutingSettings v-if="hasRuntime" ref="routingRef" :key="[store.workspace, store.runtimeId, agent].join('|')"
      :workspace="store.workspace!" :runtime-id="store.runtimeId!" :agent="agent" :providers="providers"
      :can-switch-mode="canSwitchMode"
      @settings="onRoutingSettings" />
    <p v-if="!hasRuntime" class="banner warn">{{ t("ccswitch.noRuntime") }}</p>
    <div v-if="error" class="banner err" role="alert">
      <p>{{ error }}</p>
      <p v-if="ui.errorDetail" class="banner-detail">{{ ui.errorDetail }}</p>
    </div>

    <!-- 手测 r2: switch feedback (progress card + ✓ completion) rides the
         GLOBAL toast — bottom-center, font-scale-aware, both in the SAME
         spot (see the busyOp watch + activate in the script). -->

    <!-- PP r3: the agent toggle crossfades (out-in). PP r4: NO stale dim —
         the dimmed-list flash read as a broken middle state (user ruling);
         the swap is a soft 200ms fade. PP r5: the loading branch covers the
         fetch window (the store drops the stale list on agent switch, so
         the old agent's badges never linger into the new view). -->
    <Transition name="swap" mode="out-in">
      <div class="cards" v-if="displayProviders.length" :key="agent">
        <!-- PP (D-12): the fully card-ified list — icon + name + endpoint +
             active badge; the action group is always visible (R10-1). R7: the
             native official subscription is a normal card too, with the same
             启用 action (its credentials stay native until cc-switch hosts
             them). -->
        <ProviderCard
          v-for="p in displayProviders"
          :key="p.id"
          :provider="p"
          :busy="mutating"
          :can-edit="canEdit(p)"
          :can-remove="canRemove(p)"
          :mode="routingMode"
          :enabled="snapshotMeta.ranks.has(p.id)"
          :rank="snapshotMeta.ranks.get(p.id) ?? null"
          :reorderable="routingMode !== 'direct'"
          :official="isOfficialRow(p)"
          :class="{ flash: p.id === flashId }"
          @activate="activate(p)"
          @edit="openEditPage(p)"
          @remove="remove(p)"
          @reorder-start="onReorderStart(p.id)"
          @reorder-drop="onReorderDrop(p.id)"
          @reorder-end="onReorderEnd"
          @move="moveCard(p.id, $event)"
        />
      </div>
      <p v-else-if="loading" class="empty" :key="`loading-${agent}`">
        {{ t("ccswitch.loading") }}
      </p>
      <p v-else-if="hasRuntime" class="empty" :key="`empty-${agent}`">
        {{ t("ccswitch.empty") }}
      </p>
    </Transition>
    <!-- S8g-2 (user ruling 2026-08-29): the hidden-placeholder count note is
         GONE; the footer is now a constant usage hint. -->
    <p class="hidden-note">{{ t("ccswitch.usageHint") }}</p>

    <!-- add form -->
    </template>
  </section>
</template>

<style scoped>
/* b11 (D-5): shadcn-style provider pane — tokenized rhythm, one segmented
 * agent toggle, rounded banners, and a shared header CTA. Visual only; the
 * switch/activate/reorder wiring above is untouched. */
.ccswitch-tab {
  flex: 1; min-height: 0; min-width: 0;
  display: flex; flex-direction: column;
  gap: var(--space-2);
  background: var(--surface);
  overflow: auto; padding: var(--space-4);
  outline: none;
}
.head { display: flex; align-items: center; gap: var(--space-2); }
.spacer { flex: 1; }
/* PP r2: cc-switch-style icon chip toggle (was text pills). b11: unified
 * shadcn segmented track — muted surface, raised accent-ringed active chip. */
.agent-toggle {
  display: inline-flex; align-items: center; gap: var(--space-1);
  padding: 3px; background: var(--surface-2);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-md);
  box-shadow: var(--shadow-soft);
}
.agent-toggle button {
  display: inline-flex; align-items: center; justify-content: center;
  width: var(--control-h-md); height: var(--control-h-sm); padding: 0;
  background: none; border: none; border-radius: var(--radius-sm);
  color: var(--text-faint); cursor: pointer;
  transition: color var(--duration-fast) var(--ease),
    background-color var(--duration-fast) var(--ease),
    box-shadow var(--duration-fast) var(--ease);
}
.agent-toggle button:hover { color: var(--text-2); background: var(--surface-hover); }
.agent-toggle button.active {
  background: var(--surface-3); color: var(--accent);
  box-shadow: inset 0 0 0 1px var(--accent), var(--shadow-soft);
}
.agent-toggle button:disabled { opacity: 0.45; cursor: default; }
.agent-toggle button svg { display: block; }

.banner {
  padding: var(--space-2) var(--space-3);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md); font-size: var(--font-sm);
}
.banner.warn { background: var(--warn-bg); border-color: var(--warn-border); color: var(--warn-fg); }
.banner.err { background: var(--error-bg); border-color: var(--error-border); color: var(--error-fg); }
.banner.ok { background: var(--success-bg); border-color: var(--success); color: var(--success); }
/* Manual-test r5 #3: the mapped message alone hid the diagnosis — render
 * the WorkbenchError.technical_detail under it when they differ. */
.banner .banner-detail {
  margin: var(--space-1) 0 0;
  font-size: var(--font-xs);
  opacity: 0.85;
  word-break: break-all;
  user-select: text;
}
.cards { display: flex; flex-direction: column; gap: var(--space-2); }
.cards .flash { animation: row-flash 1.3s var(--ease); }
@keyframes row-flash {
  0% { background: var(--accent-soft); }
  100% { background: var(--surface-2); }
}
/* PP (D-12): the old table styles went with the card-ification; row-flash
 * still animates the newly-current CARD. */
.empty {
  margin: var(--space-8) 0;
  color: var(--text-muted); font-size: var(--font-md);
  text-align: center;
}
.hidden-note {
  margin: var(--space-3) 0 0;
  font-size: var(--font-xs); color: var(--text-faint);
  text-align: center;
}
/* Header-level actions follow the shared shadcn control sizing (scoped so the
 * icon chip toggle above keeps its compact hit area). */
.head > button {
  min-height: var(--control-h-md); padding: 0 var(--space-4);
  background: var(--surface-3); color: var(--text-2);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md);
  font-size: var(--font-sm); font-weight: 600; cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease),
    color var(--duration-fast) var(--ease);
}
.head > button:hover:not(:disabled) { background: var(--surface-hover); color: var(--text); }
.head > button:disabled { opacity: 0.45; cursor: default; }
.head > button.primary {
  background: var(--accent); border-color: var(--accent);
  color: var(--accent-fg); box-shadow: var(--shadow-soft);
}
.head > button.primary:hover:not(:disabled) { background: var(--accent-hover); color: var(--accent-fg); }
.head > button.danger { background: var(--error-bg); color: var(--error-fg); }

/* [1m] toggle rides inline at the end of the three applicable slots. */

/* --- IDEA-5 (5d): the mapping section --- */
.roles-title { font-size: var(--font-sm); color: var(--text-2); font-weight: 600; }
button.ghost { background: transparent; }

/* 手测 r2: switch feedback styles live in the GLOBAL ToastHost now. */
/* PP r3/r4: agent-toggle crossfade — soft 200ms fade, no stale dim. */
.swap-enter-active, .swap-leave-active {
  transition: opacity var(--duration-normal) var(--ease),
              transform var(--duration-normal) var(--ease);
}
.swap-enter-from { opacity: 0; transform: translateY(4px); }
.swap-leave-to { opacity: 0; transform: translateY(-4px); }
.toast-enter-active { transition: opacity var(--duration-normal) var(--ease), transform var(--duration-normal) var(--ease); }
.toast-leave-active { transition: opacity var(--duration-normal) var(--ease); }
.toast-enter-from { opacity: 0; transform: translateX(-50%) translateY(8px); }
.toast-leave-to { opacity: 0; }

/* S3.6: users who ask the OS for less motion get instant state changes. */
@media (prefers-reduced-motion: reduce) {
  .cards .flash { animation: none; }
  .swap-enter-active, .swap-leave-active { transition: none; }
}
</style>
