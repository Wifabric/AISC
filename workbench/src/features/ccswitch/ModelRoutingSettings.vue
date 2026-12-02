<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useCcSwitchUiStore, type CcSwitchAgent } from "../../stores/ccSwitchUi";
import type { ModelRoutingSettings } from "../../lib/ipc";
import type { CcSwitchProvider } from "../../types";

const props = defineProps<{ workspace: string; runtimeId: string; agent: CcSwitchAgent; providers: CcSwitchProvider[] }>();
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
const choices = computed(() => settings.value?.providers.filter(p => p.models.includes(model.value)) ?? []);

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
    if (!models.value.includes(model.value)) model.value = models.value[0] ?? "";
    selectModel();
  } catch (e) {
    error.value = (e as {technical_detail?: string; message?: string})?.technical_detail || (e as Error)?.message || String(e);
  } finally {
    busy.value = false;
  }
}
watch([open, () => props.providers], () => { if (open.value) void update({action: "get"}); });
function save() {
  const allowed = backups.value.filter(id => id !== preferred.value && choices.value.some(p => p.id === id));
  void update({action: "save", mode: "routing", model: model.value, targets: [preferred.value, ...allowed]});
}
</script>

<template>
  <details class="routing" @toggle="open = ($event.target as HTMLDetailsElement).open">
    <summary>{{ t("ccswitch.modelRouting") }}</summary>
    <div v-if="error" role="alert">{{ error }}</div>
    <template v-if="settings">
      <p>{{ t(settings.mode === "aggregate" ? "ccswitch.aggregateOn" :
        settings.mode === "routing" ? "ccswitch.routingOn" : "ccswitch.routingOff") }}</p>
      <button v-if="settings.mode !== 'aggregate'" :disabled="busy" @click="update({action:'mode', mode:'aggregate'})">
        {{ t("ccswitch.aggregateUse") }}
      </button>
      <button v-if="settings.mode !== 'routing' && Object.keys(settings.rules).length" :disabled="busy || !settings.active"
        @click="update({action:'mode', mode:'routing'})">{{ t("ccswitch.routingUse") }}</button>
      <fieldset v-if="settings.providers.length" :disabled="busy">
        <legend>{{ t("ccswitch.aggregateProviders") }}</legend>
        <label v-for="p in settings.providers" :key="p.id">
          {{ p.name }}
          <span v-if="p.current">{{ t("ccswitch.aggregateCurrent") }}</span>
          <select v-else :value="p.policy" @change="update({action:'eligibility', provider:p.id,
            policy:($event.target as HTMLSelectElement).value})">
            <option value="inherit">{{ t(p.queue_enabled ? "ccswitch.queueEnabled" : "ccswitch.queueDisabled") }}</option>
            <option value="enabled">{{ t("ccswitch.aggregateEnable") }}</option>
            <option value="disabled">{{ t("ccswitch.aggregateDisable") }}</option>
          </select>
        </label>
      </fieldset>
      <p v-if="!settings.active">{{ t("ccswitch.routingActivate") }}</p>
      <p v-if="agent === 'codex' && providers.some(p => p.base_url && !settings?.providers.some(row => row.id === p.id))">
        {{ t("ccswitch.routingOwnKey") }}
      </p>
      <fieldset :disabled="busy || !settings.active">
        <label>{{ t("ccswitch.routingModel") }}
          <select v-model="model" @change="selectModel"><option v-for="m in models" :key="m">{{ m }}</option></select>
        </label>
        <label>{{ t("ccswitch.routingPreferred") }}
          <select v-model="preferred">
            <option value="" disabled>—</option>
            <option v-for="p in choices" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </label>
        <fieldset>
          <legend>{{ t("ccswitch.routingBackups") }}</legend>
          <label v-for="p in choices.filter(p => p.id !== preferred)" :key="p.id">
            <input v-model="backups" type="checkbox" :value="p.id" />{{ p.name }}
          </label>
        </fieldset>
        <button :disabled="!preferred" @click="save">{{ t("ccswitch.routingSave") }}</button>
      </fieldset>
      <button v-if="settings.mode !== 'direct'" :disabled="busy" @click="update({action:'mode', mode:'direct'})">
        {{ t("ccswitch.routingDirect") }}
      </button>
    </template>
  </details>
</template>

<style scoped>
.routing { padding: var(--space-2); color: var(--text-2); }
summary { cursor: pointer; }
fieldset { display: grid; gap: var(--space-2); border: 0; padding: var(--space-1); }
label { display: flex; gap: var(--space-2); align-items: center; }
select { min-width: 0; max-width: 100%; }
</style>
