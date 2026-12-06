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
    <div>
      <button @click="emit('done', null)">{{ t("common.cancel") }}</button>
      <button class="primary" :disabled="tooLarge || (mode !== 'empty' && !text.trim())"
        @click="emit('done', { conversation: source, text })">{{ t("ccswitch.newConfirm") }}</button>
    </div>
  </section>
</template>

<style scoped>
.context-picker { display: grid; align-content: start; gap: var(--space-2); color: var(--text-2); }
h2, h3, p { margin: 0; }
fieldset, .entry { display: flex; gap: var(--space-2); align-items: baseline; }
.entry { margin-block: var(--space-1); white-space: pre-wrap; overflow-wrap: anywhere; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 16rem; overflow: auto; background: var(--surface-2); padding: var(--space-2); }
button, select, textarea { font: inherit; color: var(--text-2); background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: var(--space-1); }
button.primary { margin-inline-start: var(--space-2); color: var(--accent-fg); background: var(--accent); }
button:disabled { opacity: .5; }
</style>
