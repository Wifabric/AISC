<script setup lang="ts">
/**
 * R10-2 (D-18/D-19): connection-mode picker + candidate-pool controller.
 * Card order is persisted through the backend's global `reorder` op by the tab.
 */
import { onMounted, onUnmounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useCcSwitchUiStore, type CcSwitchAgent } from "../../stores/ccSwitchUi";
import type { ModelRoutingSettings } from "../../lib/ipc";
import type { CcSwitchProvider, RoutingMode } from "../../types";

const props = defineProps<{
  workspace: string; runtimeId: string; agent: CcSwitchAgent; providers: CcSwitchProvider[];
  /** D-20 subitem 1–2: the tab owns the open-tab guard for mode switches. */
  canSwitchMode?: () => Promise<boolean>;
}>();
const emit = defineEmits<{ settings: [ModelRoutingSettings | undefined] }>();
const { t } = useI18n();
const ui = useCcSwitchUiStore();
const settings = ref<ModelRoutingSettings>();
const busy = ref(false);
const error = ref("");
// R4 (#3): direct / routing is one global single-select PER
// engine — the segmented control is always visible, not folded away.
const MODES: readonly RoutingMode[] = ["direct", "routing"];
type Mode = RoutingMode;
const MODE_LABELS: Record<Mode, string> = {
  direct: "ccswitch.mode.direct",
  routing: "ccswitch.mode.routing",
};
async function setMode(mode: Mode) {
  if (settings.value?.mode === mode) return;
  if (props.canSwitchMode && !(await props.canSwitchMode())) return;
  await update({ action: "mode", mode });
}
// R5 (#3): routing enable is a multi-select candidate pool.
function setEligibility(providerId: string, enabled: boolean): Promise<void> {
  const mode = settings.value?.mode;
  if (mode !== "routing") return Promise.resolve();
  return update({ action: "eligibility", mode, provider: providerId,
    policy: enabled ? "enabled" : "disabled" });
}
// 误1 (#3): the card's 启用 button follows the mode. In routing it
// flips this Provider's candidate-pool membership instead of cc-switch current.
async function toggleCandidate(providerId: string): Promise<void> {
  const row = settings.value?.providers.find((p) => p.id === providerId);
  if (row) await setEligibility(providerId, !row.enabled);
}
/** R10-2: persist the card order. The backend validates the full unique list
 * against the candidate pool and returns the snapshot the tab re-renders. */
async function reorder(order: string[]): Promise<void> {
  await update({ action: "reorder", order });
}
defineExpose({ toggleCandidate, reorder });

onUnmounted(ui.onRoutingResult((ws, rt, agent, result) => {
  if (busy.value || ws !== props.workspace || rt !== props.runtimeId || agent !== props.agent) return;
  settings.value = result;
  error.value = "";
  emit("settings", result);
}));

async function load(request: object): Promise<void> {
  settings.value = await ui.routing<ModelRoutingSettings>(
    props.workspace, props.runtimeId, props.agent, request);
  emit("settings", settings.value);
}

async function update(request: { action: string; [key: string]: unknown }): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    await load(request);
  } catch (e) {
    const detail = (e as {technical_detail?: string})?.technical_detail || (e as Error)?.message || "";
    error.value = t(detail.includes("Cannot disable the last enabled routing provider")
      ? "ccswitch.lastProvider" : "ccswitch.routingError");
    // A failed native write may have persisted a new mode or candidate set.
    // Fetch that intent so the user can undo it without reopening the panel.
    if (request.action !== "get") {
      const original = error.value;
      try {
        await load({ action: "get" });
        error.value = settings.value?.sync_pending ? "" : original;
      } catch { /* keep the original error */ }
    }
  } finally {
    busy.value = false;
  }
}
// The card list changes after add/edit/activate — refresh eligibility so the
// snapshot's enabled/order stays in step with the providers on screen.
watch(() => props.providers, () => { void update({ action: "get" }); });
// The mode read-out is always on screen, so load it on mount.
onMounted(() => { void update({ action: "get" }); });
</script>

<template>
  <div class="mode-switch" role="radiogroup" :aria-label="t('ccswitch.modelRouting')">
    <button
      v-for="m in MODES"
      :key="m"
      type="button"
      role="radio"
      :data-mode="m"
      :aria-checked="settings?.mode === m"
      :class="{ active: settings?.mode === m }"
      :disabled="busy || !settings"
      @click="setMode(m)"
    >{{ t(MODE_LABELS[m]) }}</button>
  </div>
  <p v-if="error" class="hint err" role="alert">{{ error }}</p>
  <div v-if="settings?.sync_pending" class="hint err" role="alert">
    <strong>{{ agent === "claude" ? "Claude" : "Codex" }}</strong>
    {{ t("ccswitch." + (settings.sync_state || "routingPending")) }}
    <span v-if="settings.retries_left">{{ t("ccswitch.retriesLeft", { count: settings.retries_left }) }}</span>
    <button type="button" class="btn" :disabled="busy" @click="update({ action: 'retry' })">
      {{ t("app.error.retry") }}
    </button>
    <details v-if="settings.sync_detail">
      <summary>{{ t("ccswitch.routingDetails") }}</summary>
      {{ settings.sync_detail }}
    </details>
  </div>
  <p v-else-if="settings && !error" class="hint">
    {{ t(settings.mode === "routing" ? "ccswitch.routingOn" : "ccswitch.routingOff") }}
  </p>
  <p v-if="agent === 'codex' && settings?.mode === 'routing'" class="hint">
    {{ t("ccswitch.codexRoutingRefresh") }}
  </p>
  <p v-if="settings?.mode === 'routing' && !settings.sync_pending && !settings.providers.some(p => p.enabled && !p.official)" class="hint warn">
    {{ t("ccswitch.routingActivate") }}
  </p>
</template>

<style scoped>
/* b11 (D-5): shadcn-style segmented control — a muted track with a raised,
 * accent-ringed selected segment. Visual only; mode wiring is unchanged. */
.mode-switch {
  display: flex; flex-wrap: wrap; align-self: stretch; gap: 2px;
  margin: 0; padding: 3px;
  background: var(--surface-2);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-soft);
}
.mode-switch button {
  flex: 1;
  display: inline-flex; align-items: center; justify-content: center;
  min-height: var(--control-h-sm); padding: 0 var(--space-1);
  background: none; border: none; border-radius: var(--radius-sm);
  color: var(--text-muted); font-size: var(--font-sm); font-weight: 500; cursor: pointer;
  transition: color var(--duration-fast) var(--ease),
              background-color var(--duration-fast) var(--ease),
              box-shadow var(--duration-fast) var(--ease);
}
.mode-switch button:hover:not(:disabled) { color: var(--text-2); background: var(--surface-hover); }
.mode-switch button.active {
  background: var(--surface-3); color: var(--accent); font-weight: 600;
  box-shadow: inset 0 0 0 1px var(--accent), var(--shadow-soft);
}
.mode-switch button:disabled { opacity: 0.45; cursor: default; }
.hint { margin: 0; color: var(--text-muted); font-size: var(--font-sm); }
.hint.err { color: var(--error-fg); overflow-wrap: anywhere; }
.hint summary { cursor: pointer; }
.hint.warn { color: var(--warn-fg); }
</style>
