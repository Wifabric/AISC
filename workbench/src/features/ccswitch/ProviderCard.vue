<script setup lang="ts">
/**
 * ProviderCard (PP, D-12): the desktop-parity card row — icon + name +
 * endpoint + "current" badge, with the always-visible action group. PP r2:
 * activation lives on a dedicated button (cc-switch style), never the
 * card body.
 * R7: the native official subscription renders through this SAME card (the
 * old pinned pseudo-card is gone). `canEdit`/`canRemove` stay
 * capability-driven for every Provider row; until cc-switch hosts official
 * credentials, the native-login row cannot be deleted (and Claude's cannot
 * be edited). In direct mode, reselecting the current provider pins it.
 * R10-2: routing expose a left ⋮⋮ drag handle (HTML5 drag) plus
 * ▲/▼ buttons for touch/keyboard — the card list order IS the fallback chain.
 */
import { computed } from "vue";
import { useI18n } from "vue-i18n";
import type { CcSwitchProvider, RoutingMode } from "../../types";

const { t } = useI18n();
const props = withDefaults(defineProps<{
  provider: CcSwitchProvider;
  busy: boolean;
  canEdit: boolean;
  canRemove: boolean;
  /** R10-1: highlight follows the active connection mode. Direct marks the
   * unique current row; routing mark candidate-pool membership and
   * the fallback order number. Pure presentation — activation is unchanged. */
  mode?: RoutingMode;
  enabled?: boolean;
  rank?: number | null;
  /** R10-2: routing only — dragging/keyboard reorders the list. */
  reorderable?: boolean;
  /** D-20 subitem 6: the official subscription is direct-only; its 启用
   * button is disabled in routing. */
  official?: boolean;
}>(), { mode: "direct", enabled: false, rank: null, reorderable: false, official: false });
const emit = defineEmits<{
  (e: "activate"): void;
  (e: "edit"): void;
  (e: "remove"): void;
  (e: "reorder-start"): void;
  (e: "reorder-drop"): void;
  (e: "reorder-end"): void;
  (e: "move", direction: -1 | 1): void;
}>();

const isDirect = computed(() => props.mode === "direct");
const isActive = computed(() =>
  isDirect.value ? props.provider.is_current : props.enabled);
const needsKey = computed(() => !props.official && !props.provider.has_api_key);
const startDisabled = computed(() =>
  props.busy || needsKey.value || (!isDirect.value && props.official));
const action = computed(() => {
  if (isDirect.value) {
    return isActive.value
      ? { label: t("common.refresh"), title: props.official ? t("ccswitch.reloginHint") : t("ccswitch.reselectHint") }
      : { label: t("ccswitch.switchBtn"), title: t("ccswitch.activateHint") };
  }
  if (props.official) return { label: t("ccswitch.enableBtn"), title: t("ccswitch.officialDirectOnly") };
  const mode = t(`ccswitch.mode.${props.mode}`);
  return isActive.value
    ? { label: t("ccswitch.disableBtn"), title: t("ccswitch.disableHint", { mode }) }
    : { label: t("ccswitch.enableBtn"), title: t("ccswitch.enableHint", { mode }) };
});

/** Icon resolution: the db icon is a BRAND ID for the official rows
 * ('anthropic' / 'openai' — rendered as inline SVG marks, 手测 r6#2: the
 * raw id leaking through the r5 boundary fix rendered as literal text) or a
 * free-form glyph; anything else falls to the first character of the name. */
const brand = computed(() =>
  props.provider.icon === "anthropic" || props.provider.icon === "openai"
    ? props.provider.icon : "");
const displayName = computed(() =>
  props.provider.name || props.provider.id);
const glyph = computed(() => props.provider.icon && !brand.value
  ? props.provider.icon
  : displayName.value.trim().charAt(0).toUpperCase());
const glyphColor = computed(() => props.provider.icon_color || "");
/** 手测 r5#3 (2026-09-12): hot-swap makes the effective model invisible in
 * the CLI (it displays its startup name forever) — the CURRENT card states
 * what requests actually run on: the primary slot (claude role env) or the
 * row's model (codex). */
const actualModel = computed(() => {
  if (!isDirect.value || !props.provider.is_current) return "";
  const env = props.provider.role_env ?? {};
  return env.ANTHROPIC_MODEL || env.ANTHROPIC_DEFAULT_OPUS_MODEL
    || props.provider.model || "";
});

/** R10-2: Firefox only starts a drag when dataTransfer carries data. */
function onDragStart(event: DragEvent): void {
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", props.provider.id);
  }
  emit("reorder-start");
}
</script>

<template>
  <!-- R10-1: the active card is accent-bordered and tinted, with a 当前 badge
       (direct) or 已启用 badge + fallback rank (routing). -->
  <div class="card" :class="{
         current: isDirect && provider.is_current,
         enabled: !isDirect && isActive,
         dim: !isDirect && !isActive,
       }"
       :title="isDirect && provider.is_current ? t('ccswitch.currentHint') : undefined"
       @dragover.prevent
       @drop.prevent="reorderable && emit('reorder-drop')">
    <div class="identity">
      <span class="glyph" :style="glyphColor ? { color: glyphColor } : {}" aria-hidden="true">
        <!-- Claude's 8-spoke starburst mark (claude-official rows). -->
        <svg v-if="brand === 'anthropic'" width="18" height="18" viewBox="0 0 24 24"
             fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round">
          <path d="M15.2 12H22M14.26 14.26l4.81 4.81M12 15.2V22M9.74 14.26l-4.81 4.81M8.8 12H2M9.74 9.74L4.93 4.93M12 8.8V2M14.26 9.74l4.81-4.81" />
        </svg>
        <!-- OpenAI's six-petal knot (codex-official rows). -->
        <svg v-else-if="brand === 'openai'" width="18" height="18" viewBox="0 0 24 24"
             fill="none" stroke="currentColor" stroke-width="1.6">
          <ellipse cx="12" cy="12" rx="3.6" ry="10" />
          <ellipse cx="12" cy="12" rx="3.6" ry="10" transform="rotate(30 12 12)" />
          <ellipse cx="12" cy="12" rx="3.6" ry="10" transform="rotate(60 12 12)" />
          <ellipse cx="12" cy="12" rx="3.6" ry="10" transform="rotate(90 12 12)" />
          <ellipse cx="12" cy="12" rx="3.6" ry="10" transform="rotate(120 12 12)" />
          <ellipse cx="12" cy="12" rx="3.6" ry="10" transform="rotate(150 12 12)" />
        </svg>
        <template v-else>{{ glyph }}</template>
      </span>
      <span class="meta">
        <span class="title-row">
          <span class="name" :title="displayName">
            {{ displayName }}
            <span v-if="provider.notes" class="note" :title="provider.notes">✎</span>
          </span>
          <span v-if="isDirect && provider.is_current"
                class="badge current">{{ t("ccswitch.badge.current") }}</span>
          <span v-else-if="!isDirect && isActive"
                class="badge enabled">{{ t("ccswitch.badge.enabled") }}</span>
        </span>
        <span class="url" :title="provider.base_url">{{ provider.base_url }}</span>
        <span v-if="needsKey" class="actual">{{ t("ccswitch.noKey") }}</span>
        <span v-else-if="actualModel" class="actual">{{ t("ccswitch.actualModel") }}：{{ actualModel }}</span>
      </span>
    </div>
    <!-- R10-2: left ⋮⋮ handle for HTML5 drag; ▲/▼ remain reachable by touch
         and keyboard (the handle also answers ArrowUp/ArrowDown). -->
    <span v-if="reorderable" class="handle-group" @click.stop @keydown.stop>
      <button class="drag-handle" type="button" :draggable="!busy"
              aria-keyshortcuts="ArrowUp ArrowDown"
              :title="t('ccswitch.reorderHandle')"
              :aria-label="`${displayName} · ${t('ccswitch.reorderHandle')}`"
              @dragstart.stop="onDragStart($event)"
              @dragend.stop="emit('reorder-end')"
              @keydown.up.prevent.stop="emit('move', -1)"
              @keydown.down.prevent.stop="emit('move', 1)">⋮⋮</button>
      <span class="move-col">
        <button class="move up" type="button" :disabled="busy"
                :aria-label="`${displayName} ▲`"
                @click.stop="emit('move', -1)">▲</button>
        <button class="move down" type="button" :disabled="busy"
                :aria-label="`${displayName} ▼`"
                @click.stop="emit('move', 1)">▼</button>
      </span>
    </span>
    <span v-if="!isDirect && isActive && rank" class="rank"
          :aria-label="t('ccswitch.fallbackRank', { rank })">
      {{ rank }}
    </span>
    <span class="actions persistent" @click.stop @keydown.stop>
      <button class="start" :disabled="startDisabled" :title="action.title"
              @click="emit('activate')">
        {{ action.label }}
      </button>
      <button v-if="canEdit" class="edit" :disabled="busy"
              :title="t('ccswitch.edit')" @click="emit('edit')">✎</button>
      <button v-if="canRemove" class="danger" :disabled="busy"
              :title="t('ccswitch.delete')" @click="emit('remove')">🗑</button>
    </span>
  </div>
</template>

<style scoped>
/* b11 (D-5): shadcn-style provider card — rounded-lg surface, quiet border,
 * soft lift on hover, accent ring + tint for the active/enabled row. Pure
 * visual; the R10 badge/rank/action semantics and class names are unchanged. */
.card {
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
  padding: var(--space-3);
  background: var(--surface-2);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-soft);
  transition: border-color var(--duration-normal) var(--ease),
              background-color var(--duration-normal) var(--ease),
              box-shadow var(--duration-normal) var(--ease);
}
.card:hover, .card:focus-within {
  border-color: var(--border-strong);
  box-shadow: var(--shadow-1);
}
.card.current, .card.enabled {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent), var(--shadow-soft);
}
.card.dim { opacity: 0.62; }
/* R10-2: the reorder affordance sits left of the rank. */
.handle-group {
  flex: none; display: inline-flex; align-items: center; gap: var(--space-1);
  color: var(--text-faint);
}
.drag-handle {
  padding: 0 var(--space-1); background: none; border: none;
  border-radius: var(--radius-sm); cursor: grab;
  color: inherit; font-size: var(--font-md); line-height: 1;
  letter-spacing: -1px;
}
.drag-handle:hover { color: var(--text-2); background: var(--surface-hover); }
.drag-handle:active { cursor: grabbing; }
.drag-handle:focus-visible, .move:focus-visible {
  outline: none; box-shadow: 0 0 0 2px var(--accent-soft);
}
.move-col { display: inline-flex; flex-direction: column; gap: 2px; }
.move {
  width: 16px; height: 14px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--surface-3); color: var(--text-muted);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-sm);
  font-size: 8px; line-height: 1; cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease),
    color var(--duration-fast) var(--ease);
}
.move:hover:not(:disabled) { color: var(--text); background: var(--surface-hover); }
.move:disabled { opacity: 0.45; cursor: default; }
.rank {
  flex: none; width: 22px; height: 22px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: var(--radius-sm); background: var(--surface-3);
  color: var(--text-muted); font-size: var(--font-xs); font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.glyph {
  flex: none; width: 36px; height: 36px; border-radius: var(--radius-full);
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--surface-3); color: var(--text-2);
  border: var(--border-w) solid var(--border);
  font-size: var(--font-md); font-weight: 600;
}
/* Give identity its own line in the dock. Wide panels can fit controls beside it. */
.identity {
  display: flex; align-items: center; gap: var(--space-2);
  flex: 1 1 280px; min-width: 0;
}
.meta { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.title-row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1); min-width: 0; }
.name {
  flex: 1 1 96px; min-width: 0; font-size: var(--font-base); color: var(--text);
  font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.note { color: var(--text-faint); margin-left: var(--space-1); }
.badge {
  flex: none; display: inline-flex; align-items: center;
  min-height: 18px; padding: 0 var(--space-2); border-radius: var(--radius-sm);
  font-size: var(--font-xs); font-weight: 600;
}
.badge.current { background: var(--accent); color: var(--accent-fg); }
.badge.enabled { background: var(--success-soft); color: var(--success); }
.url {
  font-size: var(--font-xs); color: var(--text-muted); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
}
.actual {
  font-size: var(--font-xs); color: var(--accent); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; font-weight: 600;
}
.actions { display: inline-flex; flex-wrap: wrap; margin-left: auto; gap: var(--space-1); }
.actions button {
  min-width: var(--control-h-sm); min-height: var(--control-h-sm); padding: 0 var(--space-2);
  background: var(--surface-3); color: var(--text-muted);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-sm);
  cursor: pointer; font-size: var(--font-sm);
  transition: background-color var(--duration-fast) var(--ease),
    color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease);
}
.actions button:hover:not(:disabled) { color: var(--text); background: var(--surface-hover); }
.actions .start {
  background: var(--accent); color: var(--accent-fg);
  border-color: var(--accent); font-weight: 600;
  box-shadow: var(--shadow-soft);
}
.actions .start:hover:not(:disabled) { background: var(--accent-hover); color: var(--accent-fg); }
.actions button.danger:hover:not(:disabled) { color: var(--error-fg); border-color: var(--error-border); background: var(--error-bg); }
.actions button:disabled { opacity: 0.45; cursor: default; }
</style>
