<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useRuntimeStore } from "../../stores/runtime";
import type { LegacyCodexChoice, LegacyCodexSource } from "../../stores/workspaceRuntime";
import type { ConversationReadMessage } from "../../types";

const props = defineProps<{ sources: LegacyCodexSource[]; destination: string; managedCount: number }>();
const emit = defineEmits<{ done: [choice: LegacyCodexChoice | null] }>();
const { t } = useI18n();
const store = useRuntimeStore();
const source = ref(props.sources[0]!.conversation);
const mode = ref<"empty" | "messages" | "excerpt">("empty");
const messages = ref<ConversationReadMessage[]>([]);
const selected = ref<number[]>([]);
const excerpt = ref("");
const before = ref(0);
const loading = ref(false);
const error = ref("");
let fileSize = 0;
const omitted = ref(0);
const malformed = ref(0);
let generation = 0;

async function load(earlier = false) {
  const request = ++generation;
  loading.value = true;
  error.value = "";
  try {
    const page = await store.readLegacyCodexPage(source.value, earlier ? before.value : undefined);
    if (generation !== request) return;
    if (page.conversation_id !== source.value || page.agent !== "codex") throw new Error(t("history.viewer.workspaceChanged"));
    if (earlier && page.file_size !== fileSize) {
      selected.value = []; messages.value = []; before.value = 0;
      throw new Error(t("ccswitch.newHistoryChanged"));
    }
    fileSize = page.file_size;
    omitted.value = page.omitted_entries ?? 0;
    malformed.value = page.malformed_lines;
    const pageText = page.messages.filter(m => m.kind === "message" && m.role !== "tool" && m.text);
    messages.value = earlier ? [...pageText, ...messages.value] : pageText;
    before.value = page.start;
  } catch (e) {
    if (generation === request) error.value = (e as Error).message || String(e);
  } finally {
    if (generation === request) loading.value = false;
  }
}
watch([source, mode], () => {
  generation++;
  before.value = 0; messages.value = []; selected.value = []; excerpt.value = "";
  omitted.value = 0; malformed.value = 0;
  loading.value = false; error.value = "";
  if (mode.value === "messages") void load();
}, { flush: "sync" });

const text = computed(() => mode.value === "messages"
  ? messages.value.filter(m => selected.value.includes(m.ordinal)).map(m => m.text).join("\n\n")
  : mode.value === "excerpt" ? excerpt.value : "");
const tooLarge = computed(() => new TextEncoder().encode(text.value).length > 65536);
function editSelected() {
  const initial = text.value;
  mode.value = "excerpt";
  excerpt.value = initial;
}
</script>

<template>
  <section class="context-picker" @keydown.esc.stop="emit('done', null)">
    <h2>{{ t("ccswitch.newTitle") }}</h2>
    <p>{{ t("ccswitch.newDestination", { destination }) }}</p>
    <label>{{ t("ccswitch.newSource") }}
      <select v-model="source">
        <option v-for="s in sources" :key="s.conversation" :value="s.conversation">{{ s.title }} · {{ s.conversation }}</option>
      </select>
    </label>
    <p>{{ t("ccswitch.newReturn") }}</p>
    <p v-if="sources.length > 1">{{ t("ccswitch.newPark", { count: sources.length - 1 }) }}</p>
    <p v-if="managedCount">{{ t("ccswitch.newResume", { count: managedCount }) }}</p>
    <fieldset>
      <legend>{{ t("ccswitch.newContext") }}</legend>
      <label v-for="option in (['empty', 'messages', 'excerpt'] as const)" :key="option">
        <input v-model="mode" type="radio" :value="option" /> {{ t(`ccswitch.context.${option}`) }}
      </label>
    </fieldset>
    <div v-if="mode === 'messages'">
      <button v-if="before || error" :disabled="loading" @click="load(before > 0)">{{ t("history.viewer.loadEarlier") }}</button>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="omitted || malformed">{{ t("history.viewer.partial", { omitted, malformed }) }}</p>
      <p v-if="loading">{{ t("ccswitch.loading") }}</p>
      <label v-for="m in messages" :key="m.ordinal" class="entry">
        <input v-model="selected" type="checkbox" :value="m.ordinal" />
        <span>{{ t(m.role === "user" ? "ccswitch.newUser" : "ccswitch.newAssistant") }} · {{ m.text }}</span>
      </label>
      <button v-if="selected.length" @click="editSelected">{{ t("ccswitch.context.excerpt") }}</button>
    </div>
    <textarea v-if="mode === 'excerpt'" v-model="excerpt" rows="6" :aria-label="t('ccswitch.context.excerpt')" />
    <h3>{{ t("ccswitch.newPreview") }}</h3>
    <pre>{{ text || t("ccswitch.context.empty") }}</pre>
    <p v-if="tooLarge" role="alert">{{ t("ccswitch.newLimit") }}</p>
    <div class="actions">
      <button @click="emit('done', null)">{{ t("common.cancel") }}</button>
      <button class="primary" :disabled="tooLarge || (mode !== 'empty' && !text.trim())"
        @click="emit('done', { conversation: source, text })">{{ t("ccswitch.newConfirm") }}</button>
    </div>
  </section>
</template>

<style scoped>
/* b11 (D-5): legacy-codex context picker under the shared shadcn form look. */
.context-picker {
  display: grid; grid-template-columns: minmax(0, 1fr); align-content: start;
  gap: var(--space-3); color: var(--text-2); overflow-wrap: anywhere;
}
fieldset, select, textarea, button { min-width: 0; max-width: 100%; }
.actions { display: flex; flex-wrap: wrap; gap: var(--space-2); }
h2 { margin: 0; font-size: var(--font-lg); color: var(--text); }
h3 { margin: 0; font-size: var(--font-sm); color: var(--text-2); text-transform: uppercase; letter-spacing: 0.4px; }
p { margin: 0; font-size: var(--font-sm); }
fieldset {
  display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center;
  margin: 0; padding: var(--space-3);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-lg);
  background: var(--surface-2);
}
legend { padding: 0 var(--space-1); font-size: var(--font-xs); color: var(--text-muted); }
.entry {
  display: flex; gap: var(--space-2); align-items: baseline;
  margin-block: var(--space-1); white-space: pre-wrap; overflow-wrap: anywhere;
}
pre {
  margin: 0; white-space: pre-wrap; overflow-wrap: anywhere;
  max-height: 16rem; overflow: auto;
  background: var(--surface-2); border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md); padding: var(--space-3); font-size: var(--font-sm);
}
button, select, textarea {
  font: inherit; color: var(--text-2); background: var(--surface-3);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-md);
  padding: 0 var(--space-3); min-height: var(--control-h-md); font-size: var(--font-sm);
  transition: background-color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease);
}
textarea {
  min-height: calc(var(--control-h-md) * 3);
  padding: var(--space-2) var(--space-3); resize: vertical;
}
button { cursor: pointer; }
button:hover:not(:disabled) { background: var(--surface-hover); color: var(--text); border-color: var(--accent); }
button.primary {
  color: var(--accent-fg);
  background: var(--accent); border-color: var(--accent); box-shadow: var(--shadow-soft);
}
button.primary:hover:not(:disabled) { background: var(--accent-hover); color: var(--accent-fg); }
button:disabled { opacity: .5; cursor: default; }
</style>
