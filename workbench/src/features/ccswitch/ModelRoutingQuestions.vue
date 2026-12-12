<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useToastStore } from "../../stores/toast";
import { useRuntimeStore } from "../../stores/runtime";
import { useCcSwitchUiStore } from "../../stores/ccSwitchUi";
import type { ModelRoutingQuestion } from "../../lib/ipc";

const store = useRuntimeStore();
const toast = useToastStore();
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
    const result = await ui.routing<{pending: ModelRoutingQuestion[]; failover?: boolean}>(store.workspace!, store.runtimeId!, "claude",
      {action: "pending"});
    if (generation !== token) return;
    pending.value = result.pending;
    if (result.failover) toast.success(t("ccswitch.failoverSuccess"));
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
/* b11 (D-5): routing prompt card — shadcn panel surface + menu shadow. */
.questions {
  position: fixed; bottom: var(--space-4); right: var(--space-4); z-index: 100;
  max-width: 28rem; max-height: 60vh; overflow: auto;
  padding: var(--space-4);
  color: var(--text-2); background: var(--surface-2);
  border: var(--border-w) solid var(--border-2);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-menu);
}
.questions section {
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
}
.questions section > p { flex-basis: 100%; margin: 0; font-size: var(--font-sm); }
.questions > p { margin: var(--space-1) 0 0; font-size: var(--font-xs); color: var(--error-fg); }
.questions button {
  min-height: var(--control-h-sm); padding: 0 var(--space-3);
  background: var(--surface-3); color: var(--text-2);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-md);
  font-size: var(--font-sm); cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease);
}
.questions button:hover:not(:disabled) { background: var(--surface-hover); border-color: var(--accent); color: var(--text); }
.questions button:disabled { opacity: 0.45; cursor: default; }
</style>
