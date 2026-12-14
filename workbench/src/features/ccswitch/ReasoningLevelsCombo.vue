<script setup lang="ts">
/**
 * ReasoningLevelsCombo (D-7, 2026-09-19): cc-switch-desktop-style multi
 * select for thinking levels — a read-only input showing the comma-joined
 * selection; clicking opens a checkbox dropdown with a search box.
 * v-model: string[] of canonical level ids.
 */
import { computed, ref } from "vue";
import { useI18n } from "vue-i18n";

const { t } = useI18n();
const props = defineProps<{
  modelValue: string[];
  levels?: string[];
  placeholder?: string;
}>();
const emit = defineEmits<{
  (e: "update:modelValue", value: string[]): void;
}>();

const open = ref(false);
const query = ref("");
const LEVELS = props.levels ?? [
  "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra",
];

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  return q ? LEVELS.filter((lv) => lv.includes(q)) : [...LEVELS];
});

function toggle(lv: string): void {
  const cur = props.modelValue ?? [];
  const next = cur.includes(lv)
    ? cur.filter((x) => x !== lv)
    : [...cur, lv];
  // Keep the canonical dropdown order regardless of click order.
  next.sort((a, b) => LEVELS.indexOf(a as never) - LEVELS.indexOf(b as never));
  emit("update:modelValue", next);
}

function close(): void {
  open.value = false;
  query.value = "";
}
</script>

<template>
  <div class="rl-combo">
    <button type="button" class="box" @click="open = !open">
      <span :class="{ placeholder: !(modelValue ?? []).length }">
        {{ (modelValue ?? []).join(", ") || (placeholder ?? t("ccswitch.mapping.levelsPh")) }}
      </span>
      <span class="chev" :class="{ up: open }">⌄</span>
    </button>
    <div v-if="open" class="dd">
      <input
        v-model="query"
        class="search"
        :placeholder="t('ccswitch.mapping.levelsSearch')"
        spellcheck="false"
      />
      <label v-for="lv in filtered" :key="lv" class="opt">
        <input
          type="checkbox"
          :checked="(modelValue ?? []).includes(lv)"
          @change="toggle(lv)"
        />
        <span>{{ lv }}</span>
        <span v-if="(modelValue ?? []).includes(lv)" class="check">✓</span>
      </label>
      <p v-if="!filtered.length" class="empty">{{ t("ccswitch.mapping.levelsNoMatch") }}</p>
      <button type="button" class="done" @click="close">
        {{ t("ccswitch.mapping.levelsDone") }}
      </button>
    </div>
  </div>
</template>

<style scoped>
/* b11 (D-5): shadcn-style trigger + popover surface (rounded, menu shadow). */
.rl-combo { position: relative; flex: 1; min-width: 0; }
.box {
  width: 100%; box-sizing: border-box; text-align: left; cursor: pointer;
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-2);
  background: var(--surface); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-md);
  min-height: var(--control-h-md); padding: 0 var(--space-2); font-size: var(--font-sm);
  transition: border-color var(--duration-fast) var(--ease),
    box-shadow var(--duration-fast) var(--ease);
}
.box:hover { border-color: var(--accent); }
.box:focus-visible { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.box .placeholder { color: var(--text-faint); }
.chev { color: var(--text-faint); transition: transform var(--duration-fast) var(--ease); }
.chev.up { transform: rotate(180deg); }
.dd {
  position: absolute; z-index: var(--z-menu); left: 0; right: 0; top: calc(100% + var(--space-1));
  background: var(--surface-2); border: var(--border-w) solid var(--border-2);
  border-radius: var(--radius-lg); box-shadow: var(--shadow-menu);
  max-height: 280px; overflow: auto; padding: var(--space-1);
}
.search {
  width: 100%; box-sizing: border-box; margin-bottom: var(--space-1);
  background: var(--surface); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-md);
  min-height: var(--control-h-md); padding: 0 var(--space-2); font-size: var(--font-sm);
}
.search:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.opt {
  display: flex; align-items: center; gap: var(--space-2); cursor: pointer;
  padding: var(--space-1) var(--space-2); border-radius: var(--radius-sm); font-size: var(--font-sm);
  color: var(--text);
}
.opt:hover { background: var(--surface-hover); }
.opt .check { margin-left: auto; color: var(--accent); font-weight: 700; }
.empty { font-size: var(--font-xs); color: var(--text-faint); margin: var(--space-1) var(--space-2); }
.done {
  width: 100%; margin-top: var(--space-1); cursor: pointer;
  background: var(--accent-soft); color: var(--accent);
  border: var(--border-w) solid var(--accent); border-radius: var(--radius-md);
  min-height: var(--control-h-md); font-size: var(--font-sm); font-weight: 600;
}
.done:hover { background: var(--surface-hover); }
</style>
