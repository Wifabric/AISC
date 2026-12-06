<script setup lang="ts">
/**
 * ModelMappingEditor (PP, D-12): the desktop-parity mapping table.
 *
 * - claude: three ROLE rows (Sonnet/Opus/Haiku → upstream model) plus a
 *   collapsed "advanced" pair (default model / subagent). The data shape is
 *   the five role-env slots the adapter has always carried — this is a
 *   view-layer re-projection of the SAME storage, not a new contract.
 * - codex: the three-column catalog editor (model / display name / context
 *   window) writing `modelCatalog` — the /model list source. Rows are
 *   add/remove; the fetch-models candidates dropdown inserts rows.
 */
import { computed, ref } from "vue";
import { useI18n } from "vue-i18n";
import type { CcSwitchCatalogEntry } from "../../types";
import ReasoningLevelsCombo from "./ReasoningLevelsCombo.vue";

const { t } = useI18n();
const props = defineProps<{
  agent: "claude" | "codex";
  official?: boolean;
  /** claude: the five role-env slots (v-model style, mutated in place). */
  roles?: Record<string, string>;
  /** claude: role-slot metadata (key/label/[1m] eligibility). */
  roleSlots?: Array<{ key: string; label: string; oneM?: boolean }>;
  /** codex: catalog rows (v-model style, mutated in place). */
  catalog?: CcSwitchCatalogEntry[];
  /** candidate model ids from fetch-models + known_models (dropdown). */
  candidates?: string[];
}>();

const advancedOpen = ref(false);

// D-7: per-model thinking levels — the ReasoningLevelsCombo (cc-switch
// desktop parity) writes the row's level set; the default follows it.
function onLevelsChanged(row: CcSwitchCatalogEntry): void {
  // Keep the default inside the chosen set (empty set → 自动).
  if ((row.reasoning_levels ?? []).length
      && !row.reasoning_levels!.includes(row.default_reasoning_level ?? "")) {
    row.default_reasoning_level = row.reasoning_levels![row.reasoning_levels!.length - 1];
  }
}

const mainRoles = computed(() =>
  (props.roleSlots ?? []).filter((s) =>
    ["ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
     "ANTHROPIC_DEFAULT_HAIKU_MODEL"].includes(s.key)),
);
const advRoles = computed(() =>
  (props.roleSlots ?? []).filter((s) =>
    ["ANTHROPIC_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL"].includes(s.key)),
);

function addCatalogRow(): void {
  (props.catalog ?? []).push({
    // b10 (user ruling): GLM/codesome-era models are 1M-class; 128000 was
    // codex's unknown-model fallback, not a sane default for a NEW row.
    model: "", display_name: "", context_window: props.official ? 0 : 1000000,
    reasoning_levels: [], default_reasoning_level: "",
  });
}

function removeCatalogRow(i: number): void {
  (props.catalog ?? []).splice(i, 1);
}

const ONE_M = "[1m]";
/** IDEA-5 round 4 parity: the [1m] suffix is legal on MODEL/OPUS/SONNET
 * only; the toggle appends/strips it on the slot's current value. */
function hasOneM(key: string): boolean {
  return (props.roles?.[key] ?? "").endsWith(ONE_M);
}
function toggleOneM(key: string): void {
  if (!props.roles) return;
  const value = props.roles[key] ?? "";
  props.roles[key] = hasOneM(key)
    ? value.slice(0, -ONE_M.length)
    : (value ? value + ONE_M : value);
}
</script>

<template>
  <!-- claude: role mapping table -->
  <div v-if="agent === 'claude'" class="mapping" role="group"
       :aria-label="t('ccswitch.mapping.title')">
    <p class="hint">{{ t("ccswitch.mapping.claudeHint") }}</p>
    <div v-for="slot in mainRoles" :key="slot.key" class="row">
      <span class="role">{{ slot.label }}</span>
      <input
        list="pp-map-candidates"
        :value="roles?.[slot.key] ?? ''"
        :placeholder="t('ccswitch.mapping.placeholder')"
        @input="roles && (roles[slot.key] = ($event.target as HTMLInputElement).value)"
      />
      <button v-if="slot.oneM" class="icon one-m" :class="{ on: hasOneM(slot.key) }"
              :title="t('ccswitch.mapping.oneMTip')"
              :aria-pressed="hasOneM(slot.key)"
              @click="toggleOneM(slot.key)">1M</button>
    </div>
    <datalist id="pp-map-candidates">
      <option v-for="c in candidates" :key="c" :value="c" />
    </datalist>
    <button class="link" @click="advancedOpen = !advancedOpen">
      {{ advancedOpen ? t("ccswitch.mapping.advHide") : t("ccswitch.mapping.advShow") }}
    </button>
    <div v-if="advancedOpen" class="adv">
      <div v-for="slot in advRoles" :key="slot.key" class="row">
        <span class="role">{{ slot.label }}</span>
        <input
          list="pp-map-candidates"
          :value="roles?.[slot.key] ?? ''"
          :placeholder="t('ccswitch.mapping.placeholder')"
          @input="roles && (roles[slot.key] = ($event.target as HTMLInputElement).value)"
        />
        <button v-if="slot.oneM" class="icon one-m" :class="{ on: hasOneM(slot.key) }"
                :title="t('ccswitch.mapping.oneMTip')"
                :aria-pressed="hasOneM(slot.key)"
                @click="toggleOneM(slot.key)">1M</button>
      </div>
    </div>
  </div>

  <!-- codex: three-column catalog editor -->
  <div v-else class="mapping" :class="{ official }" role="group" :aria-label="t('ccswitch.mapping.title')">
    <p class="hint">{{ official ? t("ccswitch.mapping.officialHint") : t("ccswitch.mapping.codexHint") }}</p>
    <p v-if="!official" class="hint">{{ t("ccswitch.mapping.levelsHint") }}</p>
    <div class="cat-head">
      <span>{{ t("ccswitch.mapping.colModel") }}</span>
      <span>{{ t("ccswitch.mapping.colName") }}</span>
      <span>{{ t("ccswitch.mapping.colWindow") }}</span>
      <span v-if="!official">{{ t("ccswitch.mapping.colLevels") }}</span>
      <span v-if="!official">{{ t("ccswitch.mapping.colDefault") }}</span>
      <span></span>
    </div>
    <div v-for="(row, i) in catalog" :key="i" class="cat-row">
      <input
        list="pp-cat-candidates"
        v-model="row.model"
        :placeholder="t('ccswitch.mapping.placeholder')"
      />
      <input v-model="row.display_name" :placeholder="t('ccswitch.mapping.namePh')" />
      <input
        type="number" min="1000" step="1000"
        :value="row.context_window || (official ? '' : 1000000)"
        @input="row.context_window = Number(($event.target as HTMLInputElement).value) || (official ? 0 : 1000000)"
      />
      <!-- D-7: cc-switch desktop parity — the per-model level set is a
           searchable checkbox dropdown (multi-select), plus the row's
           default level ("自动" = follow the config default). -->
      <ReasoningLevelsCombo v-if="!official"
        :model-value="row.reasoning_levels ?? []"
        @update:model-value="(v) => { row.reasoning_levels = v; onLevelsChanged(row); }"
      />
      <select v-if="!official" :value="row.default_reasoning_level ?? ''"
              :disabled="!(row.reasoning_levels ?? []).length"
              @change="row.default_reasoning_level = ($event.target as HTMLSelectElement).value">
        <option value="">{{ t("ccswitch.mapping.defaultAuto") }}</option>
        <option v-for="lv in (row.reasoning_levels ?? [])" :key="lv" :value="lv">{{ lv }}</option>
      </select>
      <button class="icon del" :title="t('ccswitch.mapping.remove')"
              :aria-label="t('ccswitch.mapping.remove')"
              @click="removeCatalogRow(i)">×</button>
    </div>
    <datalist id="pp-cat-candidates">
      <option v-for="c in candidates" :key="c" :value="c" />
    </datalist>
    <button class="link" @click="addCatalogRow">＋ {{ t("ccswitch.mapping.add") }}</button>
  </div>
</template>

<style scoped>
.mapping { display: flex; flex-direction: column; gap: var(--space-3); }
/* b3: the advanced block used to be a bare wrapper div that swallowed the
 * flex gap — MODEL/SUBAGENT rows rendered border-to-border (user report). */
.adv { display: flex; flex-direction: column; gap: var(--space-2); }
.hint { font-size: var(--font-xs); color: var(--text-faint); margin: 0; }
.row { display: flex; align-items: center; gap: var(--space-2); }
.role { width: 120px; flex: none; font-size: var(--font-sm); color: var(--text-2); }
input {
  flex: 1; min-width: 120px; box-sizing: border-box;
  background: var(--surface); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-md); padding: 0 var(--space-2); font-size: var(--font-sm);
  transition: border-color var(--duration-fast) var(--ease),
    box-shadow var(--duration-fast) var(--ease);
}
input:focus {
  outline: none; border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}
/* Codex catalog table: aligned boxed cells; the delete cell shares the field
 * surface so the row reads as one unit, flipping to danger only on hover. */
.cat-row input { box-sizing: border-box; min-width: 0; }
.official .cat-head, .official .cat-row { grid-template-columns: 1fr 1fr 92px 30px; }
input[type="number"] { width: 100%; }
.cat-head {
  display: grid; grid-template-columns: 1fr 0.7fr 92px 1.9fr 84px 30px;
  gap: var(--space-2); align-items: center;
  padding-bottom: var(--space-1);
  border-bottom: var(--border-w) solid var(--border);
  font-size: var(--font-xs); font-weight: 600; color: var(--text-faint);
  letter-spacing: 0.3px;
}
.cat-row {
  display: grid; grid-template-columns: 1fr 0.7fr 92px 1.9fr 84px 30px;
  gap: var(--space-2); align-items: stretch;
}
.cat-row select {
  background: var(--surface); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-md); padding: 0 var(--space-1); font-size: var(--font-xs);
}
button.icon { min-width: 24px; min-height: 24px; padding: 0; background: none; border: none; color: var(--text-muted); cursor: pointer; font-size: var(--font-md); }
button.icon.del {
  box-sizing: border-box;
  width: 30px; min-height: var(--control-h-md); padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--surface);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-sm);
  color: var(--text-muted); font-weight: 600;
  transition: color var(--duration-normal) var(--ease),
    border-color var(--duration-normal) var(--ease),
    background-color var(--duration-normal) var(--ease);
}
button.icon.del:hover { color: var(--error-fg); border-color: var(--error-border); background: var(--error-bg); }
/* PP r3 (user ruling): a proper toggle chip instead of the raw "[1m]" text
 * squished against the input — solid accent when on, quiet ghost when off. */
button.icon.one-m {
  flex: none; min-width: 38px; min-height: var(--control-h-md); padding: 0 8px;
  font-size: var(--font-xs); font-weight: 600; letter-spacing: 0.4px;
  color: var(--text-faint); background: none;
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  transition: color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease),
    background-color var(--duration-fast) var(--ease);
}
button.icon.one-m:hover { color: var(--text-2); }
button.icon.one-m.on { color: var(--accent-fg); border-color: var(--accent); background: var(--accent); }
button.link {
  align-self: stretch;
  display: inline-flex; align-items: center; justify-content: center;
  min-height: var(--control-h-md);
  background: none; color: var(--text-muted);
  border: 1px dashed var(--border-strong); border-radius: var(--radius-sm);
  cursor: pointer; padding: 0 var(--space-3);
  font-size: var(--font-sm); font-weight: 600;
  transition: color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease),
    background-color var(--duration-fast) var(--ease);
}
button.link:hover { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
</style>

