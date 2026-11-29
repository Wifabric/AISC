<script setup lang="ts">
/**
 * b25 (T6 redo): the user-visible Markdown view for a terminal pane.
 *
 * b18 rendered the pane through the terminal SGR pipeline, so it never matched
 * the Work Records preview. This view instead mounts `RecordContent` — the
 * exact renderer used by the reader (`recordMarkdown.ts`) — so the pane's
 * decoded text renders identically (markdown, tables, math, code highlighting,
 * path links, code copy). The live xterm byte stream underneath is untouched;
 * this view is an opt-in overlay.
 */
import { ref } from "vue";
import RecordContent from "../history/RecordContent.vue";

defineProps<{ text: string; workspace?: string }>();

const rootEl = ref<HTMLElement | null>(null);
function scrollToBottom(): void {
  const el = rootEl.value;
  if (el) el.scrollTop = el.scrollHeight;
}
defineExpose({ scrollToBottom });
</script>

<template>
  <div ref="rootEl" class="md-output" data-testid="markdown-output">
    <RecordContent :text="text" :workspace="workspace ?? ''" />
  </div>
</template>

<style scoped>
.md-output {
  height: 100%;
  overflow: auto;
  padding: 8px 12px;
  color: var(--text);
  background: var(--bg);
  /* b25: the overlay must not inherit a selection-blocking ancestor; text in
   * the preview is selectable and copyable. */
  -webkit-user-select: text;
  user-select: text;
}
</style>
