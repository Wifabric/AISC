<script setup lang="ts">
/**
 * Shared directory browser (extracted from WorkspacePicker F2-B, preview.5 R9).
 *
 * One UI for every "pick a directory" / "browse the filesystem" surface:
 * the startup workspace picker, the explorer's "move to folder" dialog and
 * the remote "show in file manager" fallback. Paths are treated as opaque
 * strings, so a consumer can browse absolute remote paths (remote_browse)
 * or workspace-relative paths ("" = workspace root) with the same chrome.
 *
 * `list` loads one page; it must THROW on failure (the component owns the
 * error/loading chrome). Click selects, double-click descends; `pick=false`
 * hides the confirm button and relabels close to "Close" (browse-only mode).
 */
import { computed, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { buildSearchMatcher } from "../lib/search";
import { childPath, crumbsOf, parentWithin } from "../lib/dirBrowser";

export interface DirBrowserEntry {
  name: string;
  isDir: boolean;
}
export interface DirBrowserPage {
  /** Current directory (opaque path the consumer passed back via list). */
  cwd: string;
  /** Navigation up-limit ("" for a workspace-relative root). */
  root: string;
  roots?: { name: string; path: string }[];
  entries: DirBrowserEntry[];
}

const props = withDefaults(
  defineProps<{
    list: (path: string | undefined, includeHidden: boolean) => Promise<DirBrowserPage | null>;
    /** Dialog aria-label; falls back to "Browse". */
    title?: string;
    /** Starting directory; undefined starts at the consumer's default. */
    initial?: string;
    /** Show the confirm ("choose") button. */
    pick?: boolean;
    /** Confirm button label; falls back to "Choose this directory". */
    confirmLabel?: string;
    /** Close button label; falls back to Cancel (pick) / Close (browse). */
    closeLabel?: string;
  }>(),
  { title: "", initial: undefined, pick: true, confirmLabel: "", closeLabel: "" },
);

const emit = defineEmits<{ confirm: [path: string]; close: [] }>();
const { t } = useI18n();

const page = ref<DirBrowserPage | null>(null);
const selected = ref<string | null>(null);
const showHidden = ref(false);
const query = ref("");
const busy = ref(false);
const error = ref<string | null>(null);

const confirmText = computed(() => props.confirmLabel || t("picker.browseDialog.choose"));
const closeText = computed(() =>
  props.closeLabel || (props.pick ? t("picker.browseDialog.cancel") : t("common.close")),
);

async function load(path?: string): Promise<void> {
  busy.value = true;
  error.value = null;
  try {
    const r = await props.list(path, showHidden.value);
    if (r) {
      page.value = r;
      selected.value = null;
      query.value = "";
    }
  } catch (e) {
    error.value = (e as { message?: string })?.message ?? String(e);
  } finally {
    busy.value = false;
  }
}

function toggleHidden(): void {
  showHidden.value = !showHidden.value;
  if (page.value) void load(page.value.cwd);
}
function select(name: string): void {
  selected.value = selected.value === name ? null : name;
}
function into(name: string): void {
  if (page.value) void load(childPath(page.value.cwd, name));
}
function up(): void {
  if (!page.value) return;
  const parent = parentWithin(page.value.root, page.value.cwd);
  if (parent !== null) void load(parent);
}
function close(): void {
  emit("close");
}
function confirm(): void {
  if (page.value) emit("confirm", choice.value);
}

const visible = computed(() => {
  const matcher = buildSearchMatcher(query.value);
  if (!page.value) return [] as DirBrowserEntry[];
  if (!matcher) return page.value.entries;
  return [...page.value.entries]
    .map((e) => ({ e, rank: matcher(e.name.toLowerCase()) }))
    .filter((x) => x.rank > 0)
    .sort((a, b) => b.rank - a.rank || a.e.name.localeCompare(b.e.name))
    .map((x) => x.e);
});

const crumbs = computed(() => (page.value ? crumbsOf(page.value.root, page.value.cwd) : []));

const choice = computed(() => {
  if (!page.value) return "";
  const { cwd, root } = page.value;
  return selected.value ? childPath(cwd, selected.value) : cwd === root ? root : cwd;
});

onMounted(() => {
  void load(props.initial);
});
</script>

<template>
  <div class="browse-overlay" @mousedown="close">
    <div
      class="browse"
      role="dialog"
      aria-modal="true"
      :aria-label="props.title || t('picker.browse')"
      @mousedown.stop
    >
      <div class="browse-head">
        <select
          v-if="(page?.roots?.length ?? 0) > 1"
          class="browse-roots"
          :aria-label="t('picker.browseDialog.roots')"
          :value="page?.root"
          @change="load(($event.target as HTMLSelectElement).value)"
        >
          <option v-for="root in page?.roots" :key="root.path" :value="root.path">
            {{ root.name }}
          </option>
        </select>
        <span class="crumbs">
          <template v-for="c in crumbs" :key="c.path">
            <button class="crumb" @click="load(c.path)">{{ c.label }}</button>
          </template>
        </span>
        <input
          v-model="query"
          class="browse-search"
          type="search"
          :placeholder="t('picker.browseDialog.searchPlaceholder')"
        />
        <button
          class="ui-button quiet"
          :title="showHidden ? t('picker.browseDialog.hideHidden') : t('picker.browseDialog.showHidden')"
          @click="toggleHidden"
        >{{ showHidden ? "●" : "◌" }}</button>
        <button
          class="ui-button quiet"
          :disabled="!page || page.cwd === page.root"
          @click="up"
        >↑</button>
        <button
          class="ui-button quiet"
          :title="t('picker.browseDialog.refresh')"
          @click="page && load(page.cwd)"
        >↻</button>
      </div>
      <div class="browse-list">
        <p v-if="busy" class="hint">{{ t("picker.browseDialog.loading") }}</p>
        <p v-else-if="error" class="error" role="alert">{{ error }}</p>
        <p v-else-if="!page || !page.entries.length" class="hint">{{ t("picker.browseDialog.empty") }}</p>
        <p v-else-if="!visible.length" class="hint">{{ t("picker.browseDialog.noMatches") }}</p>
        <div
          v-for="e in visible"
          :key="e.name"
          class="browse-item"
          :class="{ selected: selected === e.name }"
          role="button"
          tabindex="0"
          @click="select(e.name)"
          @dblclick="into(e.name)"
          @keyup.enter="into(e.name)"
        >
          <span class="bi-arrow" aria-hidden="true">▸</span>
          <span class="bi-name">{{ e.name }}</span>
        </div>
      </div>
      <div class="browse-foot">
        <span class="browse-path">{{ choice }}</span>
        <div class="browse-actions">
          <button class="ui-button" @click="close">{{ closeText }}</button>
          <button v-if="pick" class="ui-button primary" :disabled="!choice" @click="confirm">
            {{ confirmText }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.browse-overlay {
  position: fixed; inset: 0; z-index: 90; background: var(--scrim, rgba(0, 0, 0, 0.4));
  display: flex; align-items: center; justify-content: center;
}
.browse {
  width: 640px; max-width: 92vw;
  height: min(600px, 72vh);
  display: flex; flex-direction: column;
  background: var(--surface); border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md); box-shadow: var(--shadow-menu);
}
.browse-head {
  display: flex; align-items: center; gap: var(--space-2);
  padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--border);
}
.crumbs { display: flex; flex-wrap: wrap; gap: 2px; flex: 1; min-width: 0; }
.browse-roots {
  flex: none; max-width: 84px; padding: 3px var(--space-1);
  background: var(--surface); color: var(--text);
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  font-size: var(--font-sm);
}
.browse-roots:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: calc(-1 * var(--focus-ring-offset)); }
.browse-search {
  flex: none; width: 140px; padding: 3px var(--space-2);
  background: var(--surface); color: var(--text);
  border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  font-size: var(--font-sm);
}
.browse-search:focus-visible { outline: var(--focus-ring-width) solid var(--focus); outline-offset: calc(-1 * var(--focus-ring-offset)); }
.crumb {
  background: none; border: none; cursor: pointer; padding: 2px 4px;
  color: var(--accent); font-family: var(--font-mono); font-size: var(--font-sm);
  border-radius: var(--radius-sm);
}
.crumb:hover { background: var(--surface-hover); }
.browse-list { flex: 1; min-height: 0; overflow-y: auto; padding: var(--space-2); }
.browse-item {
  display: flex; align-items: center; gap: var(--space-2); width: 100%;
  text-align: left; padding: 7px var(--space-2);
  border: none; border-radius: var(--radius-sm);
  background: none; color: var(--text); font-size: var(--font-md, var(--font-sm));
  cursor: pointer; user-select: none;
}
.browse-item:hover, .browse-item:focus-visible { background: var(--surface-hover); }
.browse-item.selected {
  background: var(--accent-soft);
  outline: 1px solid var(--accent);
}
.bi-arrow { flex: none; color: var(--accent); font-size: var(--font-sm); }
.bi-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.browse-foot {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-2);
  padding: var(--space-2) var(--space-3); border-top: 1px solid var(--border);
}
.browse-path {
  font-family: var(--font-mono); font-size: var(--font-sm); color: var(--text-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0;
}
.browse-actions { display: flex; gap: var(--space-2); flex: none; }
.hint { font-size: var(--font-sm); color: var(--text-muted); margin: 0; }
.error { color: var(--error-fg); font-size: var(--font-sm); margin: 0; }
</style>
