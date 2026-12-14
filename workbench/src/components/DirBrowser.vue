<script setup lang="ts">
/**
 * Remote workspace selection page (D-3 redo, 2.2.2).
 *
 * One UI for every "pick a directory" / "browse the filesystem" surface:
 * the startup workspace picker (remote target only — the local target keeps
 * the native Windows Explorer dialog), the explorer's "move to folder" dialog
 * and the remote "show in file manager" fallback. Paths are treated as opaque
 * strings, so a consumer can browse absolute remote paths (remote_browse) or
 * workspace-relative paths ("" = workspace root) with the same chrome.
 *
 * Redo over the 2.2.1 R9 shared browser: an editable path bar (jump straight
 * to any remote path), folder-first ordering, breadcrumbs, and keyboard
 * navigation (↑/↓ select, Enter descend/choose, Backspace up, Esc close).
 * The props/emits contract is unchanged for existing consumers.
 *
 * `list` loads one page; it must THROW on failure (the component owns the
 * error/loading chrome). Click selects, double-click descends; `pick=false`
 * hides the confirm button and relabels close to "Close" (browse-only mode).
 */
import { computed, nextTick, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { buildSearchMatcher } from "../lib/search";
import { childPath, crumbsOf, parentWithin, rootLabelOf } from "../lib/dirBrowser";

export interface DirBrowserEntry {
  name: string;
  isDir: boolean;
}
export interface DirBrowserPage {
  /** Current directory (opaque path the consumer passed back via list). */
  cwd: string;
  /** Navigation up-limit ("" for a workspace-relative root). */
  root: string;
  /** Optional remote home; a jump-to convenience, never a containment pin. */
  home?: string | null;
  roots?: { name: string; path: string }[];
  entries: DirBrowserEntry[];
}

const props = withDefaults(
  defineProps<{
    list: (path: string | undefined, includeHidden: boolean) => Promise<DirBrowserPage | null>;
    /** Dialog aria-label; falls back to "Choose a workspace folder". */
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
/** Editable path bar — a direct jump target for remote paths. */
const pathDraft = ref("");
const listEl = ref<HTMLElement | null>(null);

const dialogTitle = computed(() => props.title || t("picker.browseDialog.title"));
const rootLabel = computed(() => (page.value ? rootLabelOf(page.value.root) : ""));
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
      pathDraft.value = r.cwd;
      void nextTick(() => listEl.value?.focus());
    }
  } catch (e) {
    error.value = (e as { message?: string })?.message ?? String(e);
  } finally {
    busy.value = false;
  }
}

/** Enter in the path bar: jump to the typed path (empty input is a no-op). */
function goPath(): void {
  const p = pathDraft.value.trim();
  if (p) void load(p);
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

function scrollSelectedIntoView(): void {
  const el = listEl.value?.querySelector<HTMLElement>(".browse-item.selected");
  el?.scrollIntoView?.({ block: "nearest" });
}

/** Keyboard model on the list: ↑/↓ rove the selection, Enter descends into a
 * selected dir (or commits the current dir when nothing is selected),
 * Backspace climbs, Esc closes. Kept off the inputs so typing never triggers it. */
function onListKey(e: KeyboardEvent): void {
  if (!page.value) return;
  const items = visible.value;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!items.length) return;
    const cur = selected.value ? items.findIndex((x) => x.name === selected.value) : -1;
    const next = e.key === "ArrowDown"
      ? Math.min(cur + 1, items.length - 1)
      : Math.max(cur - 1, 0);
    selected.value = items[next]?.name ?? null;
    scrollSelectedIntoView();
  } else if (e.key === "Enter") {
    e.preventDefault();
    if (selected.value) into(selected.value);
    else if (props.pick) confirm();
  } else if (e.key === "Backspace") {
    e.preventDefault();
    up();
  } else if (e.key === "Escape") {
    e.preventDefault();
    close();
  }
}

const visible = computed(() => {
  if (!page.value) return [] as DirBrowserEntry[];
  const matcher = buildSearchMatcher(query.value);
  if (!matcher) {
    // Folder-first, then locale order — the backend already sorts, but the
    // workspace-relative consumer does not, so this keeps every surface alike.
    return [...page.value.entries].sort(
      (a, b) => Number(b.isDir) - Number(a.isDir) || a.name.localeCompare(b.name),
    );
  }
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
      :aria-label="dialogTitle"
      @mousedown.stop
    >
      <header class="browse-head">
        <span class="browse-badge" aria-hidden="true">▤</span>
        <div class="browse-heading">
          <h2 class="browse-title">{{ dialogTitle }}</h2>
          <span v-if="page" class="browse-root">{{ rootLabel }}</span>
        </div>
        <button class="ui-icon-button sm browse-x" :aria-label="t('common.close')" @click="close">×</button>
      </header>

      <div class="browse-pathbar">
        <input
          v-model="pathDraft"
          class="browse-cwd"
          spellcheck="false"
          :placeholder="t('picker.browseDialog.pathPlaceholder')"
          :aria-label="t('picker.browseDialog.pathLabel')"
          @keyup.enter="goPath"
        />
        <button class="ui-button sm quiet" :disabled="busy" @click="goPath">
          {{ t("picker.browseDialog.go") }}
        </button>
      </div>

      <div class="browse-toolbar">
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
          <template v-for="(c, i) in crumbs" :key="c.path">
            <span v-if="i > 0" class="crumb-sep" aria-hidden="true">/</span>
            <button class="crumb" @click="load(c.path)">{{ c.label }}</button>
          </template>
        </span>
        <span class="browse-spacer" />
        <input
          v-model="query"
          class="browse-search"
          type="search"
          :placeholder="t('picker.browseDialog.searchPlaceholder')"
        />
        <button
          class="ui-button quiet browse-hidden-toggle"
          :title="showHidden ? t('picker.browseDialog.hideHidden') : t('picker.browseDialog.showHidden')"
          @click="toggleHidden"
        >{{ showHidden ? "●" : "◌" }}</button>
        <button
          v-if="page?.home"
          class="ui-button quiet"
          :title="t('picker.browseDialog.home')"
          @click="load(page.home)"
        >⌂</button>
        <button
          class="ui-button quiet"
          :title="t('picker.browseDialog.up')"
          :disabled="!page || page.cwd === page.root"
          @click="up"
        >↑</button>
        <button
          class="ui-button quiet"
          :title="t('picker.browseDialog.refresh')"
          @click="page && load(page.cwd)"
        >↻</button>
      </div>

      <div ref="listEl" class="browse-list" role="listbox" tabindex="0" @keydown="onListKey">
        <p v-if="busy" class="hint">{{ t("picker.browseDialog.loading") }}</p>
        <p v-else-if="error" class="error" role="alert">{{ error }}</p>
        <p v-else-if="!page || !page.entries.length" class="hint">{{ t("picker.browseDialog.empty") }}</p>
        <p v-else-if="!visible.length" class="hint">{{ t("picker.browseDialog.noMatches") }}</p>
        <div
          v-for="e in visible"
          :key="e.name"
          class="browse-item"
          :class="{ selected: selected === e.name }"
          role="option"
          :aria-selected="selected === e.name"
          @click="select(e.name)"
          @dblclick="into(e.name)"
        >
          <span class="bi-arrow" aria-hidden="true">{{ e.isDir ? "▸" : "·" }}</span>
          <span class="bi-name">{{ e.name }}</span>
          <span v-if="e.isDir" class="bi-enter" aria-hidden="true">↩</span>
        </div>
      </div>

      <footer class="browse-foot">
        <span class="browse-path" :title="choice">{{ choice }}</span>
        <div class="browse-actions">
          <button class="ui-button" @click="close">{{ closeText }}</button>
          <button v-if="pick" class="ui-button primary" :disabled="!choice" @click="confirm">
            {{ confirmText }}
          </button>
        </div>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.browse-overlay {
  position: fixed; inset: 0; z-index: 90; background: var(--scrim, rgba(0, 0, 0, 0.4));
  display: flex; align-items: center; justify-content: center;
}
.browse {
  width: 720px; max-width: 94vw;
  height: min(640px, 80vh);
  display: flex; flex-direction: column;
  background: var(--surface); border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-lg); box-shadow: var(--shadow-2); overflow: hidden;
}
.browse-head {
  display: flex; align-items: center; gap: var(--space-2);
  padding: var(--space-3) var(--space-4); border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}
.browse-badge {
  flex: none; display: grid; place-items: center;
  width: 30px; height: 30px; border-radius: var(--radius-sm);
  background: var(--accent-soft); color: var(--accent); font-size: var(--font-md);
}
.browse-heading { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.browse-title { margin: 0; font-size: var(--font-base); font-weight: 600; color: var(--text); }
.browse-root {
  font-family: var(--font-mono); font-size: var(--font-xs); color: var(--text-muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.browse-x { flex: none; }
.browse-pathbar {
  display: flex; align-items: center; gap: var(--space-2);
  padding: var(--space-2) var(--space-4); border-bottom: 1px solid var(--border);
}
.browse-cwd {
  flex: 1; min-width: 0;
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  min-height: var(--control-h-sm); padding: 0 var(--space-2);
  font-family: var(--font-mono); font-size: var(--font-sm);
}
.browse-toolbar {
  display: flex; align-items: center; gap: var(--space-2);
  padding: var(--space-2) var(--space-4); border-bottom: 1px solid var(--border);
}
.browse-spacer { flex: 1; }
.crumbs { display: flex; align-items: center; flex-wrap: wrap; gap: 2px; min-width: 0; }
.crumb {
  background: none; border: none; cursor: pointer; padding: 2px 4px;
  color: var(--accent); font-family: var(--font-mono); font-size: var(--font-sm);
  border-radius: var(--radius-sm);
}
.crumb:hover { background: var(--surface-hover); }
.crumb-sep { color: var(--text-faint); font-size: var(--font-sm); }
.browse-roots {
  flex: none; max-width: 96px; min-height: var(--control-h-sm); padding: 0 var(--space-1);
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  font-size: var(--font-sm);
}
.browse-search {
  flex: none; width: 150px; min-height: var(--control-h-sm); padding: 0 var(--space-2);
  background: var(--surface-3); color: var(--text);
  border: var(--border-w) solid var(--border-strong); border-radius: var(--radius-sm);
  font-size: var(--font-sm);
}
.browse-cwd:focus-visible, .browse-search:focus-visible, .browse-roots:focus-visible, .crumb:focus-visible {
  outline: var(--focus-ring-width) solid var(--focus);
  outline-offset: calc(-1 * var(--focus-ring-offset));
}
.browse-list { flex: 1; min-height: 0; overflow-y: auto; padding: var(--space-2); outline: none; }
.browse-list:focus-visible { box-shadow: inset 0 0 0 var(--focus-ring-width) var(--focus); }
.browse-item {
  display: flex; align-items: center; gap: var(--space-2); width: 100%;
  text-align: left; padding: 8px var(--space-2);
  border: none; border-radius: var(--radius-sm);
  background: none; color: var(--text); font-size: var(--font-md);
  cursor: pointer; user-select: none;
}
.browse-item:hover, .browse-item:focus-visible { background: var(--surface-hover); }
.browse-item.selected {
  background: var(--accent-soft);
  outline: 1px solid var(--accent);
}
.bi-arrow { flex: none; width: 16px; text-align: center; color: var(--accent); font-size: var(--font-sm); }
.bi-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bi-enter { flex: none; color: var(--text-faint); font-size: var(--font-sm); }
.browse-foot {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-2);
  padding: var(--space-2) var(--space-4); border-top: 1px solid var(--border);
  background: var(--surface-2);
}
.browse-path {
  font-family: var(--font-mono); font-size: var(--font-sm); color: var(--text-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0;
}
.browse-actions { display: flex; gap: var(--space-2); flex: none; }
.hint { font-size: var(--font-sm); color: var(--text-muted); margin: 0; padding: var(--space-4); }
.error { color: var(--error-fg); font-size: var(--font-sm); margin: 0; padding: var(--space-4); }
</style>
