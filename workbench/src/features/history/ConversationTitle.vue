<script setup lang="ts">
import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import { ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { useWorkspaceExplorerStore } from "../../stores/workspaceExplorer";
import type { ConversationSummary } from "../../types";

const props = defineProps<{ item: ConversationSummary }>();
const emit = defineEmits<{ stale: [] }>();
const explorer = useWorkspaceExplorerStore();
const { t } = useI18n();
const expanded = ref(false);
const title = ref<string>();
const failed = ref(false);
const copyStatus = ref("");
let request: AbortController | undefined;

// A background refresh can replace the summary even when the file hasn't changed.
watch([() => props.item.title, () => props.item.title_cursor, () => props.item.revision,
  () => props.item.conversation_id, () => props.item.agent], () => { expanded.value = false; });

watch(expanded, async (open, _, onCleanup) => {
  title.value = undefined;
  failed.value = false;
  copyStatus.value = "";
  if (!open) return;
  request = new AbortController();
  const controller = request;
  onCleanup(() => controller.abort());
  const item = props.item;
  let cursor = item.title_cursor;
  if (!cursor) { title.value = item.title; return; }
  const parts: string[] = [];
  try {
    while (cursor) {
      const page = await explorer.readConversationPage(item.conversation_id, item.agent, 1, undefined,
        { cursor, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (page.stale || page.revision !== item.revision) {
        expanded.value = false;
        emit("stale");
        return;
      }
      const part = page.messages[0];
      if (!part || page.paging_degraded || part.next_segment === cursor) {
        failed.value = true;
        return;
      }
      parts.push(part.text);
      cursor = part.next_segment;
    }
    title.value = parts.join("");
  } catch {
    if (!controller.signal.aborted) failed.value = true;
  }
});

async function copy() {
  const current = request;
  if (title.value === undefined || !current) return;
  try {
    await writeText(title.value);
    if (!current.signal.aborted) copyStatus.value = t("history.viewer.copied");
  } catch {
    if (!current.signal.aborted) copyStatus.value = t("history.viewer.copyFailed");
  }
}
</script>

<template>
  <div class="cv-title-actions">
    <button type="button" class="cv-title-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
      {{ expanded ? t("history.viewer.hideTitle") : t("history.viewer.fullTitle") }}
    </button>
    <button v-if="title !== undefined" type="button" class="cv-title-copy" @click="copy">{{ t("history.viewer.copyTitle") }}</button>
    <span v-if="failed" role="alert">{{ t("history.viewer.loadFailed") }}</span>
    <span v-else-if="expanded" role="status">{{ title === undefined ? t("history.viewer.loading") : copyStatus }}</span>
  </div>
  <div v-if="title !== undefined" class="cv-full-title" tabindex="0">{{ title }}</div>
</template>

<style scoped>
.cv-title-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin-top: 6px; color: var(--text-2); font-size: 13px; }
button { border: 0; background: transparent; padding: 2px 0; color: var(--accent); cursor: pointer; font: inherit; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.cv-full-title { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 22dvh; overflow: auto; margin-top: 8px; line-height: 1.5; }
</style>
