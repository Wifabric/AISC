<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useRuntimeStore } from "../../stores/runtime";
import { useCcSwitchUiStore } from "../../stores/ccSwitchUi";
import type { ModelRoutingQuestion } from "../../lib/ipc";

const store = useRuntimeStore();
const ui = useCcSwitchUiStore();
const { t } = useI18n();
const pending = ref<ModelRoutingQuestion[]>([]);
const error = ref("");
const deciding = ref("");
const live = computed(() => store.runtimeState === "running" && store.tabs.some(tab =>
  Object.values(tab.panes).some(p => p.sessionState === "running")));
let generation = 0;
let timer: ReturnType<typeof setTimeout>;
async function refresh(token: number) {
  try {
    const result = await ui.routing<{pending: ModelRoutingQuestion[]}>(store.workspace!, store.runtimeId!, "claude",
      {action: "pending"});
    if (generation === token) pending.value = result.pending;
  } catch {
    // Older runtimes lack this command. No pending decision can be approved offline.
    if (generation === token) pending.value = [];
  } finally {
    if (generation === token) timer = setTimeout(() => void refresh(token), 4000);
  }
}
watch([live, () => store.workspace, () => store.runtimeId], () => {
  clearTimeout(timer);
  generation++;
  pending.value = [];
  error.value = "";
  if (live.value && store.workspace && store.runtimeId) void refresh(generation);
}, {immediate: true});
onBeforeUnmount(() => { generation++; clearTimeout(timer); });

async function decide(q: ModelRoutingQuestion, decision: "confirm" | "cancel", model?: string) {
  const token = generation;
  deciding.value = q.id;
  error.value = "";
  try {
    await ui.routing(store.workspace!, store.runtimeId!, q.agent, {action: "decide", id: q.id, decision, model});
    if (token === generation) pending.value = pending.value.filter(item => item.id !== q.id);
  } catch (e) {
    if (token === generation) error.value = (e as Error)?.message ?? String(e);
  } finally {
    deciding.value = "";
  }
}
</script>

<template>
  <aside v-if="pending.length" class="questions" aria-live="polite">
    <section v-for="q in pending" :key="q.id">
      <p>{{ t(q.options?.length ? "ccswitch.chooseOtherModel" : "ccswitch.routingQuestion", q) }}</p>
      <button v-for="model in q.options" :key="model" :disabled="!!deciding"
        @click="decide(q, 'confirm', model)">{{ model }}</button>
      <button v-if="!q.options?.length" :disabled="!!deciding" @click="decide(q, 'confirm')">{{ t("ccswitch.routingConfirm") }}</button>
      <button :disabled="!!deciding" @click="decide(q, 'cancel')">{{ t("ccswitch.routingCancel") }}</button>
    </section>
    <p v-if="error" role="alert">{{ error }}</p>
  </aside>
</template>

<style scoped>
.questions { position: fixed; bottom: var(--space-4); right: var(--space-4); z-index: 100;
  max-width: 28rem; max-height: 60vh; overflow: auto; padding: var(--space-3);
  color: var(--text-2); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); }
button { margin-inline-end: var(--space-2); }
</style>
