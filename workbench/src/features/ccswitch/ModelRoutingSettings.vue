<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useCcSwitchUiStore, type CcSwitchAgent } from "../../stores/ccSwitchUi";
import type { ModelRoutingSettings } from "../../lib/ipc";
import type { CcSwitchProvider } from "../../types";

const props = defineProps<{ workspace: string; runtimeId: string; agent: CcSwitchAgent; providers: CcSwitchProvider[] }>();
const emit = defineEmits<{ settings: [ModelRoutingSettings | undefined] }>();
const { t } = useI18n();
const ui = useCcSwitchUiStore();
const open = ref(false);
const settings = ref<ModelRoutingSettings>();
const model = ref("");
const preferred = ref("");
const backups = ref<string[]>([]);
const busy = ref(false);
const error = ref("");
const models = computed(() => [...new Set(settings.value?.providers.flatMap(p => p.models))].sort());
// R5 (#3): routing/aggregate "enabled" = membership of the CURRENT mode's
// candidate pool. Preferred/backup pickers must only offer those instances.
const choices = computed(() => settings.value?.providers.filter(p => p.enabled && p.models.includes(model.value)) ?? []);
// R4 (#3): direct / routing / aggregate is one global single-select PER
// engine — the segmented control is always visible, not folded away.
const MODES = ["direct", "routing", "aggregate"] as const;
type Mode = typeof MODES[number];
const MODE_LABELS: Record<Mode, string> = {
  direct: "ccswitch.mode.direct",
  routing: "ccswitch.mode.routing",
  aggregate: "ccswitch.mode.aggregate",
};
const canRouting = computed(() => Boolean(settings.value?.active && Object.keys(settings.value?.rules ?? {}).length));
function setMode(mode: Mode) {
  if (settings.value?.mode !== mode) void update({action: "mode", mode});
}
// R5 (#3): routing/aggregate enable is a multi-select candidate pool; the
// pool lives per mode, so toggling here never touches the other mode.
function setEligibility(providerId: string, enabled: boolean): Promise<void> {
  const mode = settings.value?.mode;
  if (mode !== "routing" && mode !== "aggregate") return Promise.resolve();
  return update({action: "eligibility", mode, provider: providerId,
    policy: enabled ? "enabled" : "disabled"});
}
function toggleEligibility(provider: { id: string }, event: Event) {
  void setEligibility(provider.id, (event.target as HTMLInputElement).checked);
}
// 误1 (#3): the card's 启用 button follows the mode. In routing/aggregate it
// flips this Provider's candidate-pool membership instead of cc-switch current.
async function toggleCandidate(providerId: string): Promise<void> {
  const row = settings.value?.providers.find(p => p.id === providerId);
  if (row) await setEligibility(providerId, !row.enabled);
}
defineExpose({ toggleCandidate });

function selectModel() {
  const saved = settings.value?.rules[model.value] ?? [];
  preferred.value = saved[0] ?? "";
  backups.value = saved.slice(1);
}
async function update(request: object) {
  busy.value = true;
  error.value = "";
  try {
    settings.value = await ui.routing<ModelRoutingSettings>(props.workspace, props.runtimeId, props.agent, request);
    emit("settings", settings.value);
    if (!models.value.includes(model.value)) model.value = models.value[0] ?? "";
    selectModel();
  } catch (e) {
    error.value = (e as {technical_detail?: string; message?: string})?.technical_detail || (e as Error)?.message || String(e);
  } finally {
    busy.value = false;
  }
}
watch([open, () => props.providers], () => { if (open.value) void update({action: "get"}); });
// The mode read-out is always on screen, so load it on mount (the fold no
// longer gates the initial fetch).
onMounted(() => { void update({action: "get"}); });
function save() {
  // 误2 (#3): this editor writes a routing rule; it is only valid in routing
  // mode (aggregate providers are not routing targets).
  if (settings.value?.mode !== "routing") return;
  if (!choices.value.some(p => p.id === preferred.value)) return;
  const allowed = backups.value.filter(id => id !== preferred.value && choices.value.some(p => p.id === id));
  void update({action: "save", mode: "routing", model: model.value, targets: [preferred.value, ...allowed]});
}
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
      :disabled="busy || !settings || (m === 'routing' && !canRouting)"
      @click="setMode(m)"
    >{{ t(MODE_LABELS[m]) }}</button>
  </div>
  <details class="routing" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary>{{ t("ccswitch.modelRouting") }}</summary>
    <div v-if="error" role="alert">{{ error }}</div>
    <template v-if="settings">
      <p>{{ t(settings.mode === "aggregate" ? "ccswitch.aggregateOn" :
        settings.mode === "routing" ? "ccswitch.routingOn" : "ccswitch.routingOff") }}</p>
      <fieldset v-if="settings.providers.length && settings.mode !== 'direct'"
        class="candidates" :disabled="busy">
        <legend>{{ t(settings.mode === "routing"
          ? "ccswitch.routingCandidates" : "ccswitch.aggregateProviders") }}</legend>
        <label v-for="p in settings.providers" :key="p.id">
          <template v-if="p.current">{{ p.name }}
            <span>{{ t("ccswitch.aggregateCurrent") }}</span></template>
          <template v-else>
            <input type="checkbox" :checked="p.enabled"
              @change="toggleEligibility(p, $event)" />{{ p.name }}
          </template>
        </label>
      </fieldset>
      <p v-if="!settings.active">{{ t("ccswitch.routingActivate") }}</p>
      <p v-if="agent === 'codex' && providers.some(p => p.base_url && !settings?.providers.some(row => row.id === p.id))">
        {{ t("ccswitch.routingOwnKey") }}
      </p>
      <fieldset v-if="settings.mode === 'routing'" :disabled="busy || !settings.active">
        <label>{{ t("ccswitch.routingModel") }}
          <select v-model="model" @change="selectModel"><option v-for="m in models" :key="m">{{ m }}</option></select>
        </label>
        <label>{{ t("ccswitch.routingPreferred") }}
          <select v-model="preferred" class="preferred">
            <option value="" disabled>—</option>
            <option v-for="p in choices" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </label>
        <fieldset class="backups">
          <legend>{{ t("ccswitch.routingBackups") }}</legend>
          <label v-for="p in choices.filter(p => p.id !== preferred)" :key="p.id">
            <input v-model="backups" type="checkbox" :value="p.id" />{{ p.name }}
          </label>
        </fieldset>
        <button class="save-routing"
          :disabled="!preferred || !choices.some(p => p.id === preferred)"
          @click="save">{{ t("ccswitch.routingSave") }}</button>
      </fieldset>
    </template>
  </details>
</template>

<style scoped>
/* R10-1: shadcn-style segmented control — one full-width track, equal
 * segments, the selected segment filled with the accent tint. B mode: no
 * Tailwind/shadcn, only the semantic token palette. */
.mode-switch {
  display: flex; align-self: stretch; gap: 2px;
  margin: var(--space-2) 0 0; padding: 3px;
  background: var(--surface-2); border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md); box-shadow: var(--shadow-soft);
}
.mode-switch button {
  flex: 1;
  display: inline-flex; align-items: center; justify-content: center;
  min-height: var(--control-h-sm); padding: 0 var(--space-3);
  background: none; border: none; border-radius: var(--radius-sm);
  color: var(--text-muted); font-size: var(--font-sm); cursor: pointer;
  transition: color var(--duration-fast) var(--ease),
              background-color var(--duration-fast) var(--ease);
}
.mode-switch button:hover:not(:disabled) { color: var(--text-2); background: var(--surface-hover); }
.mode-switch button.active {
  background: var(--accent-soft); color: var(--accent);
  font-weight: 600; box-shadow: var(--shadow-soft);
}
.mode-switch button:disabled { opacity: 0.45; cursor: default; }
.routing { padding: var(--space-2); color: var(--text-2); }
summary { cursor: pointer; }
fieldset { display: grid; gap: var(--space-2); border: 0; padding: var(--space-1); }
label { display: flex; gap: var(--space-2); align-items: center; }
select { min-width: 0; max-width: 100%; }
</style>
