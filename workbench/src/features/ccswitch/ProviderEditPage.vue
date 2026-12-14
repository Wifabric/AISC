<script setup lang="ts">
/**
 * ProviderEditPage (PP, D-12): the desktop-parity dedicated editor — a full
 * view (not a popover) with 简易/高级 two tiers, mirroring the cc-switch
 * desktop workflow:
 *
 *   简易: name + base URL + API key (preset dropdown autofills on add)
 *   高级: + upstream format (BOTH agents; claude=anthropic / codex=
 *         openai_responses defaults) and the mapping editor (the former
 *         notes/website/icon「其它信息」block is retired — 2026-09-06)
 *
 * Save goes through the ccSwitchUi store (layer contract); the secret rides
 * the request only. Back with unsaved edits asks for confirmation.
 */
import { computed, reactive, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { confirm } from "@tauri-apps/plugin-dialog";
import { openUrl } from "@tauri-apps/plugin-opener";
import { useRuntimeStore } from "../../stores/runtime";
import { useCcSwitchUiStore } from "../../stores/ccSwitchUi";
import type { CcSwitchCatalogEntry, CcSwitchProvider, CcSwitchTemplate } from "../../types";
import ModelMappingEditor from "./ModelMappingEditor.vue";

const { t } = useI18n();
const props = defineProps<{
  agent: "claude" | "codex";
  /** null = add mode. */
  provider: CcSwitchProvider | null;
  /** D-6.8: the container-reported template manifest (codesome-led). */
  templates: CcSwitchTemplate[];
  busy: boolean;
  busyOp?: string;
}>();
const busyOp = computed(() => props.busyOp ?? "");
// D-20 subitem 7: both native subscriptions are editable — Codex through
// its generated model catalog, Claude through its role-slot env in place.
const official = computed(() => props.agent === "codex"
  ? props.provider?.id === "codex-official"
  : props.provider?.id === "claude-official");
const emit = defineEmits<{
  (e: "save", request: import("../../types").CcSwitchRequest, editingId: string | null): void;
  (e: "back"): void;
}>();

const tier = ref<"simple" | "advanced">("simple");
/** Add mode only: preset quick-add (server-side full autofill — base,
 * catalog, apiFormat all ride the simple path = the "按 preset 预填"
 * ruling) vs custom. */
const addMode = ref<"preset" | "custom">("preset");
/** D-6.2: the manifest is codesome-led — templates[0] IS the default
 * selection of the add flow. */
const selectedTemplate = computed<CcSwitchTemplate>(
  // b8 (#5): EDIT mode (or an unknown preset) must NOT fall back to
  // templates[0] — codesome-v3 leads the list, so editing a zhipu row was
  // driving the sk- prefix warning (and endpoint display) with codesome
  // template data. Add mode keeps the sponsored default; edit mode matches
  // the row's own template id, else NO template.
  () => {
    const row = props.provider;
    if (row) {
      return props.templates.find((x) => x.id === row.id)
        ?? { id: "", name: "" };
    }
    if (addMode.value === "preset") {
      return props.templates.find((x) => x.id === form.preset)
        ?? props.templates[0] ?? { id: "", name: "" };
    }
    return { id: "", name: "" };
  });
const form = reactive({
  id: props.templates[0]?.id ?? "", // add mode — D-6: prefilled, editable (multi-instance)
  preset: props.templates[0]?.id ?? "",
  name: props.provider?.name ?? "",
  baseUrl: props.provider?.base_url ?? "",
  apiKey: "",
  /** D-7: auto-compact watermark (tokens). Thinking levels live PER MODEL
   * ROW in the mapping table (cc-switch desktop parity — 2026-09-19). */
  compactThreshold: props.provider?.compact_threshold
    ? String(props.provider.compact_threshold) : "",
  apiFormat: (props.provider?.api_format ?? (props.agent === "codex" && !props.provider ? "openai_responses" : "anthropic")) as
    "anthropic" | "openai_chat" | "openai_responses",
  notes: props.provider?.notes ?? "",
  website: props.provider?.website_url ?? "",
  icon: props.provider?.icon ?? "",
  iconColor: props.provider?.icon_color ?? "",
});
/** D-7 add-mode prefill: the auto-compact watermark per agent. Codex 1M
 * catalogs → 900k; claude (1M-context era) → 800k. EDIT mode already
 * prefilled the STORED values in the form init (2026-09-19 user report:
 * reopening the editor showed the hardcoded default, not the saved knob). */
if (props.provider === null) {
  form.compactThreshold = props.agent === "codex" ? "900000" : "800000";
}
const parsedCompact = computed<number>(() => {
  const n = Number(form.compactThreshold);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
});
/** D-6.9: key-prefix soft check — prominent WARN, never blocks submit. */
const keyPrefixWarn = computed(() => {
  const prefix = selectedTemplate.value.key_prefix;
  if (!prefix || !form.apiKey) return "";
  return form.apiKey.startsWith(prefix)
    ? "" : prefix;
});
/** D-6: preset-mode row id — prefilled with the template id, user-editable
 * for multi-instance setups (codesome-v3-lite / codesome-v3-max). */
const rowIdError = computed(() => {
  if (!adding.value || addMode.value !== "preset") return "";
  const id = form.id.trim();
  if (!id) return t("ccswitch.edit.rowIdRequired");
  if (!/^[a-z0-9][a-z0-9\-_]{0,63}$/.test(id)) return t("ccswitch.edit.rowIdInvalid");
  if (uiStore.providers.some((p) => p.id === id)) return t("ccswitch.edit.rowIdDuplicate", { id });
  return "";
});
/** D-6/D-7: the endpoint FOLLOWS the upstream format — anthropic (S9a
 * translation) → the template's anthropic endpoint; native Responses/chat →
 * the OpenAI-side base. Mixing the two is the classic cross-wired config. */
const templateEndpoint = computed(() => {
  const tpl = selectedTemplate.value;
  if (props.agent === "claude") return tpl.claude_endpoint ?? "";
  return form.apiFormat === "anthropic"
    ? (tpl.codex_endpoint ?? "")
    : (tpl.codex_endpoint_native ?? tpl.codex_endpoint ?? "");
});
/** D-6/b2: baseUrl PREFILLS from the template (reactively — the manifest
 * can land after mount) and the user may freely overwrite. The b2 guard:
 * auto-prefill only overwrites its OWN previous value (lastAutoPrefilled) —
 * a hand-typed endpoint is never silently replaced, not even by a late
 * manifest swap or a format/template flip (D-6 keeps the endpoint following
 * the format for untouched values only). */
const lastAutoPrefilled = ref("");
function applyTemplateEndpoint(): void {
  // Edit mode never re-prefills (the row's own endpoint wins); custom-add
  // keeps whatever URL the user carried over from the preset picker.
  // (b7 accidentally inverted the first guard — add-mode prefill was dead.)
  if (props.provider !== null) return;
  if (addMode.value !== "preset") return;
  if (form.baseUrl && form.baseUrl !== lastAutoPrefilled.value) return;
  lastAutoPrefilled.value = templateEndpoint.value;
  form.baseUrl = templateEndpoint.value;
}
applyTemplateEndpoint();
watch([templateEndpoint, () => props.templates], applyTemplateEndpoint);
function onApiFormatChange(): void {
  applyTemplateEndpoint();
  touch();
}
function onPresetChange(): void {
  // Re-prefill the row id when untouched or colliding with another template.
  form.id = selectedTemplate.value.id;
  applyTemplateEndpoint();
  touch();
}
function onBaseUrlInput(): void {
  touch();
}
function openAcquire(): void {
  const url = selectedTemplate.value.acquire_url;
  if (url) void openUrl(url);
}
const roles = reactive<Record<string, string>>({ ...(props.provider?.role_env ?? {}) });
const catalog = ref<CcSwitchCatalogEntry[]>(
  (props.provider?.model_catalog ?? []).map((m) => ({
    ...m,
    reasoning_levels: [...(m.reasoning_levels ?? [])],
  })));

const ROLE_SLOTS = [
  { key: "ANTHROPIC_MODEL", labelKey: "ccswitch.role.model", oneM: true },
  { key: "ANTHROPIC_DEFAULT_OPUS_MODEL", labelKey: "ccswitch.role.opus", oneM: true },
  { key: "ANTHROPIC_DEFAULT_SONNET_MODEL", labelKey: "ccswitch.role.sonnet", oneM: true },
  { key: "ANTHROPIC_DEFAULT_HAIKU_MODEL", labelKey: "ccswitch.role.haiku", oneM: false },
  { key: "CLAUDE_CODE_SUBAGENT_MODEL", labelKey: "ccswitch.role.subagent", oneM: false },
];
const roleSlots = ROLE_SLOTS.map((s) => ({ key: s.key, label: t(s.labelKey), oneM: s.oneM }));

const modelField = ref(props.provider?.model ?? "");
/** Last fetch outcome shown inline (ok=n models / warn=message). */
const fetched = ref<{ ok: boolean; n: number; message: string } | null>(null);
const runtime = useRuntimeStore();
const uiStore = useCcSwitchUiStore();
/** PP (D-12): the fetch-models button rides the editor's mapping section
 * (same store op the old popover had; read-only, never blocks the form).
 * PP r3 (user report): the form's unsaved key rides along — fetch must
 * work BEFORE the first save, not only against the stored key. */
async function fetchNow(): Promise<void> {
  if (!runtime.runtimeId || !runtime.workspace) return;
  fetched.value = null;
  if (props.provider) {
    await uiStore.fetchModels(runtime.workspace, runtime.runtimeId, props.provider.id,
      form.apiKey || undefined);
  } else {
    // 手测 r2#3: add-mode INLINE probe — the form's endpoint+key ride the
    // stdin channel; no saved row needed.
    if (!form.baseUrl.trim()) return;
    // b2: the selected template rides along — the adapter adds the
    // template's declared OpenAI-side base as a fetch candidate.
    const templateId = addMode.value === "preset" ? form.preset : "";
    await uiStore.fetchModels(runtime.workspace, runtime.runtimeId, null,
      form.apiKey || undefined, form.baseUrl.trim(), templateId || undefined);
  }
  const key = props.provider?.id ?? "__add__";
  const r = uiStore.fetchedModels[key];
  fetched.value = r
    ? { ok: Boolean(r.available), n: r.models.length,
        message: r.available ? "" : (r.message || t("ccswitch.fetchUnavailable")) }
    : null;
}
// 2.1.11 P1: edit-time key view — an already-configured provider keeps the
// field EMPTY by default (placeholder states it) with an explicit reveal
// (eye) button that fetches the full key on demand; masked otherwise.
const keyConfigured = computed(() => props.provider?.has_api_key ?? false);
const keyVisible = ref(false);
const revealBusy = ref(false);
/** Manual-test r3: reveal failures render HERE — the store propagates them,
 * because a swallowed error made the eye button a silent no-op. */
const revealError = ref("");
const keyPlaceholder = computed(() =>
  adding.value ? "" : (keyConfigured.value ? t("ccswitch.apiKeyConfigured") : ""));
async function revealApiKey(): Promise<void> {
  if (!props.provider || !runtime.runtimeId || !runtime.workspace || revealBusy.value) return;
  revealBusy.value = true;
  revealError.value = "";
  try {
    const key = await uiStore.revealKey(
      runtime.workspace, runtime.runtimeId, props.provider.id);
    if (key) {
      form.apiKey = key;
      keyVisible.value = true;
    }
  } catch (e) {
    revealError.value =
      (e as { message?: string })?.message ?? String(e);
  } finally {
    revealBusy.value = false;
  }
}

const candidates = computed<string[]>(() => {
  if (!props.provider) {
    // add-mode: the inline probe's list (fresh fetch beats nothing-known).
    return [...(uiStore.fetchedModels["__add__"]?.models ?? [])];
  }
  return [
    ...(uiStore.fetchedModels[props.provider.id]?.models ?? []),
    ...(props.provider.known_models ?? []),
  ];
});

const adding = computed(() => props.provider === null);

/** Anything typed vs the entry snapshot? Drives the back-confirmation. */
const dirty = ref(false);
function touch(): void { dirty.value = true; }
watch(catalog, touch, { deep: true });

async function onBack(): Promise<void> {
  if (dirty.value) {
    const ok = await confirm(t("ccswitch.edit.unsavedConfirm"));
    if (!ok) return;
  }
  emit("back");
}

function buildRequest(): import("../../types").CcSwitchRequest {
  if (official.value) {
    const base = { compact_threshold: parsedCompact.value };
    if (props.agent === "claude") {
      // Claude official carries its mapping as env role slots (the backend
      // writes the row in place so the native login survives).
      return { patch: { ...base,
        env: Object.fromEntries(ROLE_SLOTS.map((s) => [s.key, roles[s.key] || null])) } };
    }
    return { patch: {
      model: modelField.value.trim(),
      ...base,
      model_catalog: { models: catalog.value.map(m => ({
        model: m.model.trim(), contextWindow: m.context_window, display_name: m.display_name.trim(),
      })) },
    } };
  }
  const extras = {
    api_format: form.apiFormat,
    notes: form.notes.trim(),
    website_url: form.website.trim(),
    icon: form.icon,
    icon_color: form.iconColor,
  };
  /** D-7 knob: auto-compact watermark. compact 0/absent = off. */
  const d7 = {
    ...(parsedCompact.value ? { compact_threshold: parsedCompact.value } : {}),
  };
  if (adding.value) {
    if (addMode.value === "preset") {
      // b7 (user verdict): preset add carries the advanced mapping layer —
      // the adapter's simple path now applies these as overrides on top of
      // the template baseline (this was H2, the "first save lost the
      // mapping" root cause).
      return { mode: "simple", id: form.id.trim() || form.preset, provider: form.preset,
               name: form.name.trim() || undefined,
               base_url: form.baseUrl.trim() || undefined,
               api_key: form.apiKey || undefined,
               // D-7: the dropdown is authoritative for the wire format —
               // it wins over the template declaration (meta.apiFormat).
               ...(props.agent === "codex" ? { api_format: form.apiFormat } : {}),
               ...(props.agent === "codex" ? { model: modelField.value.trim() || undefined } : {}),
               ...(props.agent === "claude"
                 ? { env: Object.fromEntries(ROLE_SLOTS.map((s) => [s.key, roles[s.key] || null])) }
                 : {}),
               ...(props.agent === "codex"
                 ? { model_catalog: { models: catalog.value.map((m) => ({
                     model: m.model, contextWindow: m.context_window,
                     display_name: m.display_name || undefined,
                     reasoning_levels: m.reasoning_levels?.length ? m.reasoning_levels : undefined,
                     default_reasoning_level: m.default_reasoning_level || undefined })) } }
                 : {}),
               ...d7 };
    }
    return {
      mode: "custom",
      id: form.id.trim(),
      name: form.name.trim(),
      base_url: form.baseUrl.trim(),
      api_key: form.apiKey || undefined,
      // b2 (H2): the ADD path used to drop the advanced-layer fields the
      // edit path sends — the first save silently lost them.
      ...(props.agent === "codex" ? { model: modelField.value.trim() || undefined } : {}),
      ...(props.agent === "claude"
        ? { env: Object.fromEntries(ROLE_SLOTS.map((s) => [s.key, roles[s.key] || null])) }
        : {}),
      ...d7,
      ...extras,
      ...(props.agent === "codex"
        ? { model_catalog: { models: catalog.value.map((m) => ({
            model: m.model, contextWindow: m.context_window,
            display_name: m.display_name || undefined,
            reasoning_levels: m.reasoning_levels?.length ? m.reasoning_levels : undefined,
            default_reasoning_level: m.default_reasoning_level || undefined })) } }
        : {}),
    };
  }
  return {
    api_key: form.apiKey || undefined,
    patch: {
      name: form.name.trim(),
      base_url: form.baseUrl.trim(),
      ...(props.agent === "codex" ? { model: modelField.value.trim() } : {}),
      ...(props.agent === "claude"
        ? { env: Object.fromEntries(ROLE_SLOTS.map((s) => [s.key, roles[s.key] || null])) }
        : {}),
      ...(parsedCompact.value ? { compact_threshold: parsedCompact.value } : {}),
      ...extras,
      ...(props.agent === "codex"
        ? { model_catalog: { models: catalog.value.map((m) => ({
            model: m.model, contextWindow: m.context_window,
            display_name: m.display_name || undefined,
            reasoning_levels: m.reasoning_levels?.length ? m.reasoning_levels : undefined,
            default_reasoning_level: m.default_reasoning_level || undefined })) } }
        : {}),
    },
  };
}

function onSave(): void {
  if (adding.value && addMode.value === "custom" && !form.id.trim()) return;
  if (adding.value && addMode.value === "custom" && !form.baseUrl.trim()) return;
  if (!adding.value && !official.value && !form.baseUrl.trim()) return;
  if (adding.value && addMode.value === "preset" && rowIdError.value) return;
  emit("save", buildRequest(), adding.value ? null : props.provider!.id);
}
</script>

<template>
  <div class="edit-page">
    <header class="head">
      <button class="icon back" :title="t('ccswitch.edit.back')" @click="onBack">←</button>
      <div class="head-titles">
        <span class="eyebrow">{{ agent === "claude" ? "Claude" : "Codex" }}</span>
        <h2>{{ adding ? t("ccswitch.edit.addTitle") :
          t("ccswitch.edit.title", { name: form.name || provider?.id }) }}</h2>
      </div>
      <span class="spacer" />
      <button class="primary" :disabled="busy" @click="onSave">
        {{ busy ? t("ccswitch.working") : t("ccswitch.edit.save") }}
      </button>
    </header>

    <!-- PP r4: op failures used to look like a dead button ("保存无反应")
         because the store error only rendered on the list view. -->
    <p v-if="uiStore.error" class="save-error" role="alert">{{ uiStore.error }}</p>

    <!-- Simple / advanced layers. Advanced is append-only (simple fields stay
         visible, advanced groups are added below). Official subscriptions skip
         the split entirely and render model + compact + mapping directly. -->
    <div v-if="!official" class="tiers" role="tablist">
      <button role="tab" :aria-selected="tier === 'simple'"
              :class="{ on: tier === 'simple' }" @click="tier = 'simple'">
        {{ t("ccswitch.edit.tierSimple") }}
      </button>
      <button role="tab" :aria-selected="tier === 'advanced'"
              :class="{ on: tier === 'advanced' }" @click="tier = 'advanced'">
        {{ t("ccswitch.edit.tierAdvanced") }}
      </button>
    </div>

    <div class="body">
      <!-- Add flow: preset-vs-custom selector. -->
      <section v-if="adding" class="panel add-mode">
        <div class="tiers in-panel" role="tablist">
          <button role="tab" :aria-selected="addMode === 'preset'"
                  :class="{ on: addMode === 'preset' }" @click="addMode = 'preset'; touch()">
            {{ t("ccswitch.edit.fromPreset") }}
          </button>
          <button role="tab" :aria-selected="addMode === 'custom'"
                  :class="{ on: addMode === 'custom' }" @click="addMode = 'custom'; touch()">
            {{ t("ccswitch.edit.custom") }}
          </button>
        </div>
      </section>

      <!-- Preset add: template picker + identity + endpoint + acquire CTA. -->
      <section v-if="adding && addMode === 'preset'" class="panel">
        <label class="field">
          <span>{{ t("ccswitch.preset") }}</span>
          <select v-model="form.preset" @change="onPresetChange">
            <option v-for="tpl in templates.filter(tpl => agent !== 'codex' || tpl.id !== 'volcengine-ark')" :key="tpl.id" :value="tpl.id">
              {{ tpl.name || tpl.id }}
            </option>
          </select>
        </label>
        <p v-if="selectedTemplate.description" class="hint">{{ selectedTemplate.description }}</p>
        <p class="hint">{{ t("ccswitch.edit.presetHint") }}</p>
        <!-- b2: manifest not landed yet (old image / network) — say so
             instead of silently racing the docker exec round-trip. -->
        <p v-if="uiStore.templatesSource === 'fallback'" class="hint warn">
          {{ t("ccswitch.edit.templateFallback") }}
        </p>
        <!-- R6: the display name is an instance-level field, not a brand
             constant — same-brand rows stay distinguishable on the cards. -->
        <label class="field">
          <span>{{ t("ccswitch.name") }}</span>
          <input v-model="form.name" :placeholder="selectedTemplate.name"
                 @input="touch" spellcheck="false" />
        </label>
        <!-- D-6: preset-mode row id — prefilled, editable for multi-instance
             setups (codesome-v3-lite / -max). -->
        <label class="field">
          <span>{{ t("ccswitch.edit.rowId") }}</span>
          <input v-model="form.id" :placeholder="selectedTemplate.id"
                 @input="touch" spellcheck="false" />
        </label>
        <p v-if="rowIdError" class="hint warn" role="alert">{{ rowIdError }}</p>
        <!-- D-6: the endpoint rides the add page again — prefilled from the
             template, editable (the simple path honors the override). -->
        <label class="field">
          <span>{{ t("ccswitch.baseUrl") }}</span>
          <input v-model="form.baseUrl" @input="onBaseUrlInput" spellcheck="false" />
        </label>
        <!-- D-6.2: 获取服务 rides the selected template (codesome only). -->
        <div v-if="selectedTemplate.acquire_url" class="field">
          <span />
          <button type="button" class="acquire" @click="openAcquire">
            {{ t("ccswitch.edit.acquireService") }} ↗
          </button>
        </div>
      </section>

      <!-- Custom add: identity id. -->
      <section v-if="adding && addMode === 'custom'" class="panel">
        <label class="field">
          <span>{{ t("ccswitch.id") }}</span>
          <input v-model="form.id" :placeholder="form.preset" @input="touch" />
        </label>
      </section>

      <!-- Identity / endpoint (edit and custom add; preset add owns these in
           the preset panel above). -->
      <section v-if="!adding || addMode === 'custom'" class="panel">
        <label v-if="!official" class="field"><span>{{ t("ccswitch.name") }}</span>
          <input v-model="form.name" @input="touch" /></label>
        <label v-if="!official" class="field"><span>{{ t("ccswitch.baseUrl") }}</span>
          <input v-model="form.baseUrl" @input="touch" /></label>
        <label v-if="agent === 'codex'" class="field">
          <span>{{ official ? t("ccswitch.edit.defaultModel") : t("ccswitch.model") }}</span>
          <input v-model="modelField" :list="official ? 'pp-cat-candidates' : undefined" @input="touch" /></label>
      </section>

      <!-- Secret: rendered in every non-official flow (including preset add). -->
      <section v-if="!official" class="panel">
        <label class="field"><span>{{ t("ccswitch.apiKey") }}</span>
          <span class="key-row">
            <input v-model="form.apiKey" :type="keyVisible ? 'text' : 'password'"
                   autocomplete="off" :placeholder="keyPlaceholder" @input="touch" />
            <button v-if="!adding && keyConfigured" type="button" class="ui-icon-button sm key-reveal"
                    :class="{ busy: revealBusy }"
                    :disabled="revealBusy"
                    :aria-label="revealBusy ? t('ccswitch.revealing') : (keyVisible ? t('ccswitch.apiKeyHide') : t('ccswitch.apiKeyShow'))"
                    :title="revealBusy ? t('ccswitch.revealing') : (keyVisible ? t('ccswitch.apiKeyHide') : t('ccswitch.apiKeyShow'))"
                    @click="keyVisible ? (keyVisible = false) : revealApiKey()">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
                <path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z" />
                <circle cx="8" cy="8" r="2" />
              </svg>
            </button>
          </span>
        </label>
        <p v-if="revealError" class="hint warn" role="alert">
          {{ t("ccswitch.apiKeyRevealFailed", { message: revealError }) }}
        </p>
        <!-- D-6.9: key-prefix soft check — PROMINENT warn, never blocks. -->
        <p v-if="keyPrefixWarn" class="key-prefix-warn" role="alert">
          ⚠ {{ t("ccswitch.edit.keyPrefixWarn", { prefix: keyPrefixWarn }) }}
        </p>
        <p class="hint">{{ t("ccswitch.secretHint") }}</p>
      </section>

      <!-- Advanced (and the official special case): append-only groups in the
           spec order — upstream format → compact threshold → model mapping. -->
      <template v-if="official || tier === 'advanced'">
        <section v-if="!official" class="panel">
          <label class="field">
            <span>{{ t("ccswitch.edit.apiFormat") }}</span>
            <select v-model="form.apiFormat" @change="onApiFormatChange">
              <option value="anthropic">{{ t("ccswitch.edit.fmtAnthropic") }}</option>
              <option value="openai_chat">{{ t("ccswitch.edit.fmtChat") }}</option>
              <option value="openai_responses">{{ t("ccswitch.edit.fmtResponses") }}</option>
            </select>
          </label>
          <p v-if="form.apiFormat !== 'anthropic'" class="hint">
            {{ t("ccswitch.edit.formatRouteHint") }}
          </p>
        </section>

        <section class="panel">
          <!-- D-7: auto-compact watermark (thinking levels live per mapping
               row — cc-switch desktop parity). -->
          <label class="field">
            <span>{{ t("ccswitch.edit.compactThreshold") }}</span>
            <input v-model="form.compactThreshold" inputmode="numeric"
                   :placeholder="agent === 'codex' ? '900000' : '800000'"
                   @input="touch" spellcheck="false" />
          </label>
          <p class="hint">{{ t("ccswitch.edit.compactHint") }}</p>
        </section>

        <section class="panel">
          <div class="panel-head">
            <h3 class="panel-title">{{ t("ccswitch.mapping.title") }}</h3>
          </div>
          <div v-if="provider || adding" class="field">
            <button class="fetch-btn" :disabled="busyOp === 'fetch' || (!provider && !form.baseUrl.trim())" @click="fetchNow">
              {{ busyOp === "fetch" ? t("ccswitch.fetching") : t("ccswitch.fetchModels") }}
            </button>
            <p v-if="fetched" class="hint" :class="{ warn: !fetched.ok }">
              {{ fetched.ok ? t("ccswitch.fetchDone", { n: fetched.n })
                : t("ccswitch.fetchFailed", { message: fetched.message }) }}
            </p>
          </div>
          <ModelMappingEditor
            :agent="agent"
            :official="official"
            :roles="roles"
            :role-slots="roleSlots"
            :catalog="catalog"
            :candidates="candidates"
          />
          <!-- b7 (user verdict, T3-1): the mapping layer is editable AND
               saved in template mode too — cc-switch parity. -->

          <!-- Manual-test #2 (2026-09-06): the「其它信息」section (notes /
               website / icon / icon color) is retired from the form per user
               request. The form fields + save passthrough stay — editing an
               existing provider that already has extras keeps its values
               instead of silently wiping them; new providers save empty
               extras and the provider card falls back to its default badge. -->
        </section>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* b11 (D-5): shadcn-style edit page — rounded-lg card panels, unified
 * segmented control, tokenized focus rings and control sizing. Visual only;
 * every field binding and save path is untouched. */
.edit-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: auto;
  background: var(--surface);
  color: var(--text);
}
.head {
  position: sticky;
  top: 0;
  z-index: 6;
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--surface-2);
  border-bottom: var(--border-w) solid var(--border);
}
.head-titles { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.eyebrow {
  font-size: var(--font-xs);
  color: var(--text-faint);
  text-transform: uppercase;
  letter-spacing: 0.6px;
}
.head h2 { font-size: var(--font-lg); font-weight: 600; margin: 0; color: var(--text); }
.spacer { flex: 1; }

/* Segmented control (shadcn-style track + raised, accent-ringed segment). */
.tiers {
  display: inline-flex;
  align-self: flex-start;
  gap: var(--space-1);
  margin: var(--space-3) var(--space-4) 0;
  padding: 3px;
  background: var(--surface-2);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-soft);
}
.tiers button {
  border: none;
  border-radius: var(--radius-sm);
  background: none;
  color: var(--text-muted);
  min-height: var(--control-h-sm);
  padding: 0 var(--space-4);
  font-size: var(--font-sm);
  font-weight: 600;
  cursor: pointer;
  transition: background-color var(--duration-fast) var(--ease),
    color var(--duration-fast) var(--ease),
    box-shadow var(--duration-fast) var(--ease);
}
.tiers button:hover { color: var(--text-2); background: var(--surface-hover); }
.tiers button.on {
  background: var(--surface-3);
  color: var(--accent);
  box-shadow: inset 0 0 0 1px var(--accent), var(--shadow-soft);
}
/* In-panel variant (add flow preset/custom). */
.tiers.in-panel { display: flex; align-self: stretch; margin: 0; }
.tiers.in-panel button { flex: 1; }

.save-error {
  margin: var(--space-3) var(--space-4) 0;
  padding: var(--space-2) var(--space-3);
  background: var(--error-bg);
  color: var(--error-fg);
  border: var(--border-w) solid var(--error-border);
  border-radius: var(--radius-md);
  font-size: var(--font-sm);
}

/* Grouped panels: the edit page is a stack of cards, not one long form. */
.body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-4) var(--space-6);
}
.panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4);
  background: var(--surface-2);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-soft);
}
.panel-head { display: flex; align-items: center; gap: var(--space-2); }
.panel-title {
  margin: 0;
  font-size: var(--font-xs);
  font-weight: 700;
  letter-spacing: 0.6px;
  text-transform: uppercase;
  color: var(--text-faint);
}

.field { display: flex; align-items: center; gap: var(--space-3); }
.field > span { width: 96px; font-size: var(--font-sm); color: var(--text-2); flex: none; }
input, select {
  flex: 1;
  min-width: 0;
  box-sizing: border-box;
  background: var(--surface);
  color: var(--text);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md);
  min-height: var(--control-h-md);
  padding: 0 var(--space-3);
  font-size: var(--font-sm);
  transition: border-color var(--duration-fast) var(--ease),
    box-shadow var(--duration-fast) var(--ease);
}
input:focus, select:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}
.hint { font-size: var(--font-xs); color: var(--text-faint); margin: 0; }
/* r3: failure hints (reveal error + fetch unavailable) must stand out. */
.hint.warn { color: var(--error-fg); }
/* D-6.9: the prefix warn must be UNMISSABLE — solid warn surface + border. */
.key-prefix-warn {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  background: var(--warn-bg);
  color: var(--warn-fg);
  border: var(--border-w) solid var(--warn-border);
  border-radius: var(--radius-md);
  font-size: var(--font-sm);
  font-weight: 600;
}

/* 2.1.11 P1: key field — input stays FULL width; the reveal button floats
 * inside the right edge. `.key-row` IS a `.field > span`, so opt out of the
 * label sizing explicitly (same specificity as the label rule). */
.field > span.key-row {
  position: relative;
  display: block;
  flex: 1;
  min-width: 0;
  width: auto;
}
.key-row input { width: 100%; box-sizing: border-box; padding-right: 42px; }
.key-reveal {
  position: absolute;
  right: var(--space-1);
  top: 50%;
  transform: translateY(-50%);
}
/* Manual-test r5 #2: the reveal is a full round trip (~1-3s); without a busy
 * affordance the button reads as ignored. */
.key-reveal.busy { opacity: 0.45; animation: key-reveal-pulse 1s ease-in-out infinite; }
@keyframes key-reveal-pulse { 50% { opacity: 0.15; } }

/* D-6.2: 获取服务 — sponsor-placed CTA (codesome only), no sponsor label. */
button.acquire {
  background: var(--accent-soft);
  color: var(--accent);
  border: var(--border-w) solid var(--accent);
  border-radius: var(--radius-md);
  min-height: var(--control-h-md);
  padding: 0 var(--space-3);
  font-size: var(--font-sm);
  font-weight: 600;
  transition: background-color var(--duration-fast) var(--ease);
}
button.acquire:hover { background: var(--surface-hover); }
button { cursor: pointer; font-family: inherit; }
button.primary {
  background: var(--accent);
  border: none;
  color: var(--accent-fg);
  min-height: var(--control-h-md);
  padding: 0 var(--space-4);
  border-radius: var(--radius-md);
  font-size: var(--font-sm);
  font-weight: 600;
  box-shadow: var(--shadow-soft);
  transition: background-color var(--duration-fast) var(--ease),
    opacity var(--duration-fast) var(--ease);
}
button.primary:hover:not(:disabled) { background: var(--accent-hover); }
button.primary:disabled { opacity: 0.5; cursor: default; }
button.icon {
  width: var(--control-h-md);
  height: var(--control-h-md);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--surface-3);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font-size: var(--font-md);
  padding: 0;
  transition: background-color var(--duration-fast) var(--ease),
    color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease);
}
button.icon:hover { background: var(--surface-hover); color: var(--text); border-color: var(--border-strong); }
/* Secondary action (fetch models) — always-visible outline button. */
button.fetch-btn {
  flex: none;
  min-height: var(--control-h-md);
  padding: 0 var(--space-3);
  background: var(--surface-3);
  color: var(--text);
  border: var(--border-w) solid var(--border-strong);
  border-radius: var(--radius-md);
  font-size: var(--font-sm);
  font-weight: 600;
  transition: background-color var(--duration-fast) var(--ease),
    border-color var(--duration-fast) var(--ease),
    opacity var(--duration-fast) var(--ease);
}
button.fetch-btn:hover:not(:disabled) { background: var(--surface-hover); border-color: var(--accent); }
button.fetch-btn:disabled { opacity: 0.5; cursor: default; }
button.icon.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
</style>
