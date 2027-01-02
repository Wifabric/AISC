/**
 * Stage 8e (CS-05/06): cc-switch Provider UI store — the data-plane boundary
 * for the Provider tab (layer contract F-A01: components never import ipc
 * fact commands directly). Holds the secret-free snapshot + op state; secrets
 * pass through as call arguments only (never stored here).
 */
import { defineStore } from "pinia";
import { computed, reactive, ref, watch, onScopeDispose } from "vue";
import { useWorkspacesStore } from "./workspaces";
import * as ipc from "../lib/ipc";
import type { CcSwitchProvider, CcSwitchRequest, CcSwitchTemplate, FetchModelsResult } from "../types";

export type CcSwitchAgent = "claude" | "codex";

export const useCcSwitchUiStore = defineStore("ccSwitchUi", () => {
  const agent = ref<CcSwitchAgent>("claude");
  const providers = ref<CcSwitchProvider[]>([]);
  const loading = ref(false);
  const busy = ref("");
  const error = ref<string | null>(null);
  /** Manual-test r5 #3: the mapped message alone hid the diagnosis (the
   * generic 「AISC CLI 返回错误」 bucket carries the real reason in
   * technical_detail) and the failure left NO timeline trace. The banner
   * now renders this detail line; list() failures log to the timeline. */
  const errorDetail = ref<string | null>(null);
  /** IDEA-5 (5d): last fetch-models result per provider id (the dropdown's
   * tier-1 source; unavailable results carry the upstream hint). */
  const fetchedModels = reactive<Record<string, FetchModelsResult>>({});

  /** PP r3 (user ruling): the edit dance is delete→re-add server-side, which
   * used to reorder cards after every save. First-seen order is pinned here
   * per agent — edits/additions never reshuffle the list. */
  const orderSeq = new Map<string, number>();
  function _order(id: string): number {
    let seq = orderSeq.get(id);
    if (seq === undefined) {
      seq = orderSeq.size;
      orderSeq.set(id, seq);
    }
    return seq;
  }

  function _apply(result: { providers: CcSwitchProvider[] }): void {
    // Pre-pin every id BEFORE sorting: assigning seqs inside the comparator
    // makes the result depend on the engine's comparison order.
    for (const p of result.providers) _order(p.id);
    providers.value = [...result.providers].sort((a, b) => _order(a.id) - _order(b.id));
  }

  /** 2.1.11 P1: edit-time explicit view — fetch the FULL api_key of one
   * provider. The reveal snapshot is used for the key only and is NOT
   * applied to the card list (the list must stay secret-free).
   * Manual-test r3: failures PROPAGATE — swallowing them into `null` made
   * the eye button a silent no-op whenever the chain broke (e.g. a runtime
   * container whose baked adapter predates `--reveal-id`), the exact
   * "保存无反应" dead-button pattern PP r4 fixed for save. The editor
   * renders the error inline. */
  async function revealKey(ws: string, rt: string, providerId: string): Promise<string | null> {
    const result = await ipc.ccSwitchProviders(ws, rt, agent.value, providerId);
    const row = result.providers.find((p) => p.id === providerId);
    return row?.api_key ?? null;
  }

  function _setError(e: unknown): void {
    const err = e as { message?: string; technical_detail?: string | null };
    error.value = err?.message ?? String(e);
    const detail = err?.technical_detail;
    errorDetail.value = detail && detail !== error.value ? detail : null;
  }

  async function list(ws: string, rt: string): Promise<boolean> {
    loading.value = true;
    error.value = null;
    errorDetail.value = null;
    try {
      _apply(await ipc.ccSwitchProviders(ws, rt, agent.value));
      return true;
    } catch (e) {
      _setError(e);
      void ipc.logUiEvent?.("cc_switch_list", "error",
        (e as { code?: string })?.code ?? undefined);
      return false;
    } finally {
      loading.value = false;
    }
  }

  async function switchAgent(a: CcSwitchAgent, ws: string, rt: string): Promise<void> {
    if (agent.value === a) return;
    agent.value = a;
    orderSeq.clear(); // per-agent namespace: the other agent re-pins afresh
    // PP r5 (user report): drop the stale list IMMEDIATELY — during the
    // fetch window the old agent's cards (with the 使用中 badge on the
    // wrong rows) used to linger into the new agent's view, defeating the
    // crossfade. The view's loading branch covers the gap.
    providers.value = [];
    await list(ws, rt);
  }

  async function _run(
    op: string, fn: () => Promise<{ providers: CcSwitchProvider[] }>,
    current: () => boolean = () => true,
  ): Promise<boolean> {
    busy.value = op;
    error.value = null;
    errorDetail.value = null;
    try {
      const result = await fn();
      if (current()) _apply(result);
      void ipc.logUiEvent?.(`cc_switch_${op.split(":")[0]}`, "ok");
      return true;
    } catch (e) {
      if (current()) _setError(e);
      void ipc.logUiEvent?.(`cc_switch_${op.split(":")[0]}`, "error",
        (e as { code?: string })?.code ?? undefined);
      return false;
    } finally {
      busy.value = "";
    }
  }

  function add(ws: string, rt: string, request: CcSwitchRequest): Promise<boolean> {
    return _run(`add:${request.id ?? ""}`, () =>
      ipc.ccSwitchAdd(ws, rt, agent.value, request));
  }

  function edit(
    ws: string, rt: string, providerId: string, request: CcSwitchRequest,
  ): Promise<boolean> {
    return _run(`edit:${providerId}`, () =>
      ipc.ccSwitchEdit(ws, rt, agent.value, providerId, request));
  }

  async function verifyLegacyDestination(ws: string, rt: string, officialId: string | undefined, target: CcSwitchProvider) {
    const { providers: rows } = await ipc.ccSwitchProviders(ws, rt, "codex");
    return rows.some(row => row.id === officialId && row.is_current) &&
      rows.some(row => row.id === target.id && row.name === target.name && row.base_url === target.base_url &&
        row.model === target.model && row.api_key_mask === target.api_key_mask);
  }

  async function checkConnection(ws: string, rt: string, a: CcSwitchAgent, target?: string) {
    return ipc.ccSwitchRouting<{provider_id: string; official: boolean; unified: boolean}>(
      ws, rt, a, { action: "switch-check", target });
  }

  function activate(ws: string, rt: string, providerId: string, current?: () => boolean): Promise<boolean> {
    return _run(`switch:${providerId}`, () =>
      ipc.ccSwitchSwitch(ws, rt, agent.value, providerId), current);
  }

  function remove(ws: string, rt: string, providerId: string): Promise<boolean> {
    return _run(`delete:${providerId}`, () =>
      ipc.ccSwitchDelete(ws, rt, agent.value, providerId));
  }

  /** IDEA-5 (5d): tier 1 of the mapping dropdown. Never throws to the
   * caller — failures land in the result (available=false + message) and
   * the form falls back to known models + manual input. `apiKey` (PP r3):
   * the form's unsaved key, forwarded so fetch works before the first
   * save; it rides the stdin channel only and is never stored here. */
  async function fetchModels(
    ws: string, rt: string, providerId: string | null, apiKey?: string,
    baseUrl?: string, templateId?: string,
  ): Promise<boolean> {
    // 手测 r2#3: providerId null = add-mode inline probe (form endpoint).
    const key = providerId ?? "__add__";
    busy.value = `fetch:${key}`;
    error.value = null;
    try {
      fetchedModels[key] =
        await ipc.ccSwitchFetchModels(ws, rt, agent.value, providerId, apiKey, baseUrl, templateId);
      void ipc.logUiEvent?.("cc_switch_fetch", "ok");
      return true;
    } catch (e) {
      fetchedModels[key] = {
        available: false, models: [],
        message: (e as { message?: string })?.message ?? String(e),
      };
      void ipc.logUiEvent?.("cc_switch_fetch", "error");
      return false;
    } finally {
      busy.value = "";
    }
  }

  /** O4 (D-11): the op segment of `busy` ("" | "add" | "edit" | "switch" |
   * "delete" | "fetch") — the tab uses it to scope disabling: mutating ops
   * stay mutually exclusive, while `fetch` (a read-only network query) no
   * longer freezes the whole panel. */
  const busyOp = computed(() => (busy.value ? busy.value.split(":")[0]! : ""));

  // --- D-6.8: the add-provider template manifest --------------------------
  /** FALLBACK (old image: adapter predates the `templates` op): the legacy
   * preset ids as bare templates — WITH endpoints, so the add page's
   * baseUrl prefill works even before/without a manifest fetch. The
   * codesome pair (D-6) leads and stays the DEFAULT selection; ids/order
   * mirror the module's PRESET_PROVIDERS. */
  const FALLBACK_TEMPLATES: CcSwitchTemplate[] = [
    { id: "codesome-v3", name: "Codesome V3", key_prefix: "sk-",
      acquire_url: "https://meta.codesome.cn/?aff=FAP2ASVX",
      default_model: "gpt-5.6-terra",
      claude_endpoint: "https://cc.codesome.ai",
      codex_endpoint: "https://cc.codesome.ai",
      codex_endpoint_native: "https://cc.codesome.ai/v1", codex_api_format: "anthropic" },
    { id: "codesome-2in1", name: "Codesome 二合一", key_prefix: "cr-",
      acquire_url: "https://meta.codesome.cn/?aff=FAP2ASVX",
      default_model: "gpt-5.6-terra",
      claude_endpoint: "https://v5.codesome.cn/api",
      codex_endpoint: "https://v5.codesome.cn/api",
      codex_endpoint_native: "https://v5.codesome.cn/openai", codex_api_format: "anthropic" },
    { id: "deepseek", name: "deepseek",
      claude_endpoint: "https://api.deepseek.com/anthropic",
      codex_endpoint: "https://api.deepseek.com/anthropic",
      codex_endpoint_native: "https://api.deepseek.com", codex_api_format: "anthropic" },
    { id: "volcengine-ark", name: "volcengine-ark",
      claude_endpoint: "https://ark.cn-beijing.volces.com/api/v3/anthropic",
      codex_endpoint: "https://ark.cn-beijing.volces.com/api/v3/anthropic",
      codex_endpoint_native: "https://ark.cn-beijing.volces.com/api/v3", codex_api_format: "anthropic" },
    { id: "zhipu", name: "zhipu",
      claude_endpoint: "https://open.bigmodel.cn/api/anthropic",
      codex_endpoint: "https://open.bigmodel.cn/api/anthropic",
      codex_endpoint_native: "https://open.bigmodel.cn/api/v1", codex_api_format: "anthropic" },
    { id: "kimi", name: "kimi",
      claude_endpoint: "https://api.moonshot.cn/anthropic",
      codex_endpoint: "https://api.moonshot.cn/anthropic",
      codex_endpoint_native: "https://api.moonshot.cn/v1", codex_api_format: "anthropic" },
  ];
  const templates = ref<CcSwitchTemplate[]>(FALLBACK_TEMPLATES);
  /** b7 (user report): tri-state — "pending" while the docker exec
   * round-trip is in flight (1-3s on healthy setups; the old two-state
   * flag flashed the degraded warning during that window), "manifest"
   * after it lands, "fallback" only on a settled miss (old image /
   * restricted network). */
  const templatesSource = ref<"pending" | "fallback" | "manifest">("pending");
  /** D-6.2: codesome leads (sponsor placement, no label) and is the
   * add-flow's default selection; everything else keeps manifest order. */
  function _orderTemplates(list: CcSwitchTemplate[]): CcSwitchTemplate[] {
    const codesome = list.filter((t) => t.id.startsWith("codesome"));
    const rest = list.filter((t) => !t.id.startsWith("codesome"));
    return [...codesome, ...rest];
  }
  /** Never throws: an old-image adapter (no `templates` op) keeps the
   * fallback list so the add flow still works (degraded display). */
  async function loadTemplates(ws: string, rt: string): Promise<void> {
    try {
      const result = await ipc.ccSwitchTemplates(ws, rt, agent.value);
      if (result.templates.length) {
        templates.value = _orderTemplates(result.templates);
        templatesSource.value = "manifest";
        return;
      }
    } catch {
      // fall through to the settled fallback below
    }
    templates.value = FALLBACK_TEMPLATES;
    templatesSource.value = "fallback";
  }

  // The panel may unmount while the user closes sessions. Follow the owning
  // runtime, including in the background, until the last actual tab is gone.
  const workspaces = useWorkspacesStore();
  function owner(ws: string, rt: string) {
    return [workspaces.launcher, ...workspaces.runtimes].find(instance =>
      instance.workspace.value === ws && instance.runtimeId.value === rt && rt);
  }
  function routingKey(ws: string, rt: string, a: CcSwitchAgent) {
    return JSON.stringify([ws, rt, a]);
  }
  type ResultListener = (ws: string, rt: string, a: CcSwitchAgent, settings: ipc.ModelRoutingSettings) => void;
  const listeners = new Set<ResultListener>();
  function onRoutingResult(fn: ResultListener) {
    listeners.add(fn);
    return () => { listeners.delete(fn); };
  }
  // The adapter owns the persistent attempt budget. Polling or remounting
  // the panel must neither replenish the budget nor postpone a scheduled try.
  const retries = new Map<string, ReturnType<typeof setTimeout>>();
  onScopeDispose(() => { retries.forEach(timer => clearTimeout(timer)); });
  onRoutingResult((ws, rt, a, settings) => {
    const key = routingKey(ws, rt, a);
    const left = settings.retries_left ?? 0;
    if (!settings.sync_pending || settings.sync_state === "waiting_tabs" || left <= 0) {
      clearTimeout(retries.get(key));
      retries.delete(key);
      return;
    }
    if (retries.has(key)) return;
    retries.set(key, setTimeout(() => {
      retries.delete(key);
      if (owner(ws, rt)?.status.value !== "ready") return;
      void routing(ws, rt, a, { action: "auto_retry" }).catch(() => {
        void ipc.logUiEvent?.("cc_switch_auto_retry", "error");
      });
    }, 2000 * 2 ** (3 - left)));
  });

  const waiting = reactive(new Map<string, [string, string, CcSwitchAgent]>());
  // A patrol may have deferred a migration even before the first panel read.
  // Resume once per zero-tab interval, even if reads keep returning the wait.
  const resumed = new Set<string>();
  watch(() => Array.from(waiting, ([key, [ws, rt, a]]) => {
    const instance = owner(ws, rt);
    return { key, ws, rt, a, ready: instance?.status.value === "ready", count: instance?.tabs.value.length };
  }), entries => {
    for (const { key, ws, rt, a, ready, count } of entries) {
      if (!ready || count) {
        resumed.delete(key);
        if (!ready) waiting.delete(key);
        continue;
      }
      if (resumed.has(key)) continue;
      resumed.add(key);
      void routing(ws, rt, a, { action: "resume" }).catch(() => {
        // A transport failure leaves the persisted intent available for retry.
        void ipc.logUiEvent?.("cc_switch_resume", "error");
      });
    }
  });

  const recoveries = new Map<string, Promise<unknown>>();
  // A late read must not restore a stale wait after a newer retry has settled.
  type ReadBatch = { count: number; recovery?: Promise<unknown> };
  const reads = new Map<string, ReadBatch>();
  function routing<T>(ws: string, rt: string, a: CcSwitchAgent, request: object): Promise<T> {
    const instance = owner(ws, rt);
    const guarded = !instance || instance.tabs.value.length > 0;
    const key = routingKey(ws, rt, a);
    const action = (request as { action?: string }).action;
    const recovering = action === "resume" || action === "retry" || action === "auto_retry";
    const running = recoveries.get(key);
    if (running && (recovering || action === "get")) return running as Promise<T>;

    const batch: ReadBatch | undefined = action === "get" ? reads.get(key) ?? { count: 0 } : undefined;
    if (batch) {
      batch.count++;
      reads.set(key, batch);
    }
    const call = ipc.ccSwitchRouting<T>(ws, rt, a, { ...request, has_open_tabs: guarded });
    // Release before notifying observers: the last tab may already have
    // closed while a guarded retry was reporting that it must wait.
    const settled = call.finally(() => {
      if (recovering) recoveries.delete(key);
      if (batch && --batch.count === 0 && reads.get(key) === batch) reads.delete(key);
    });
    const response = settled.then(result => {
      if (batch?.recovery) return batch.recovery as Promise<T>;
      const settings = result as ipc.ModelRoutingSettings;
      if (settings && instance && instance === owner(ws, rt)) {
        if (settings.sync_pending && settings.sync_state === "waiting_tabs") {
          if (!waiting.has(key)) waiting.set(key, [ws, rt, a]);
        } else {
          resumed.delete(key);
          waiting.delete(key);
        }
        for (const fn of listeners) fn(ws, rt, a, settings);
      }
      return result;
    });
    if (recovering) {
      recoveries.set(key, response);
      const prior = reads.get(key);
      if (prior) {
        prior.recovery = response;
        reads.delete(key);
      }
    }
    return response;
  }

  // Check each materialized workspace on startup, including background ones.
  watch(() => workspaces.runtimes.filter(r => r.status.value === "ready")
    .map(r => [r.workspace.value, r.runtimeId.value] as const), (ready, previous = []) => {
    for (const [ws, rt] of ready) {
      if (!rt || previous.some(([path, id]) => path === ws && id === rt)) continue;
      for (const a of ["claude", "codex"] as const) {
        void routing(ws, rt, a, { action: "get" }).catch(() => {
          void ipc.logUiEvent?.("cc_switch_startup", "error");
        });
      }
    }
  }, { immediate: true });

  return {
    routing, onRoutingResult,
    agent, providers, loading, busy, busyOp, error, errorDetail, fetchedModels,
    templatesSource,
    templates, loadTemplates,
    list, switchAgent, add, edit, activate, checkConnection, verifyLegacyDestination, remove, fetchModels, revealKey,
  };
});
