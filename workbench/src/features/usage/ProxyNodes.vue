<script setup lang="ts">
/**
 * b21: clash-verge-style simplified proxy panel.
 * Every proxy group is its own card; clicking a node switches that group
 * immediately (PUT through the usage store) — no「作用组下拉 + 使用节点」step.
 * On open, the group that is actually in effect is highlighted using mihomo
 * /proxies `now` semantics (GLOBAL.now), never the alphabetically-first GLOBAL.
 * All ipc still goes through the usage store (F-A01 layer contract).
 */
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import type { OutboundMode, ProxyAction, ProxyGroups, ProxyNodesResult } from "../../lib/ipc";
import { useRuntimeStore } from "../../stores/runtime";
import { useUsageStore } from "../../stores/usage";
const { t } = useI18n();
const runtime = useRuntimeStore();
const usage = useUsageStore();
const groups = ref<ProxyGroups>({});
/** Outbound mode (`mihomo mode`) — not the same thing as the GLOBAL group. */
const MODES: OutboundMode[] = ["rule", "global", "direct"];
const mode = ref<OutboundMode>("rule");
const tun = ref(false);
/** b22b: container http_proxy for NEW CLI sessions (not TUN). */
const systemProxy = ref(false);
const busy = ref(false);
const loaded = ref(false);
const error = ref("");
/** Latency per group+node, tested on demand. */
const latency = ref<Record<string, string>>({});
/** b27 (D-13): groups are collapsed by default; this set holds the expanded ones. */
const expanded = ref(new Set<string>());
/** b28 (D-14): groups the user manually pinned — auto-select skips them. */
const pinned = ref(new Set<string>());
let generation = 0;
/** D-25: apply the "TUN on by default" rule once per panel lifetime; a
 *  user's explicit toggle always wins and is never re-forced on refresh. */
let tunDefaultApplied = false;

/** b27 (D-15): GLOBAL is only meaningful in global outbound mode — hide it
 *  in rule/direct so it is not confused with the outbound "全局". */
const groupNames = computed(() =>
  Object.keys(groups.value).filter((name) => name !== "GLOBAL" || mode.value === "global"),
);

/**
 * The group currently in effect, per mihomo /proxies `now` semantics:
 * GLOBAL's `now` names the effective outbound — either a chained Selector
 * group, or the node that some group currently selects. Fall back to the
 * first real (non-GLOBAL, selectable) group. Never the alphabetical GLOBAL.
 */
function effectiveGroupOf(data: ProxyGroups): string {
  const names = Object.keys(data);
  if (!names.length) return "";
  const global = data.GLOBAL;
  if (global) {
    if (global.current && data[global.current]) return global.current;
    const holder = names.find(
      (name) => name !== "GLOBAL" && global.current && data[name].current === global.current,
    );
    if (holder) return holder;
  }
  return (
    names.find((name) => name !== "GLOBAL" && data[name].selectable !== false && data[name].current) ??
    names.find((name) => name !== "GLOBAL") ??
    names[0]
  );
}
const effectiveGroup = computed(() => effectiveGroupOf(groups.value));

function nodeKey(group: string, node: string): string {
  return `${group}\u0000${node}`;
}
function delayLabel(group: string, node: string): string {
  return latency.value[nodeKey(group, node)] ?? t("usage.nodes.untested");
}
/** Clicking a node switches its group right away — one step, no pending pick. */
function pickNode(group: string, node: string): void {
  const data = groups.value[group];
  if (!data || data.selectable === false || node === data.current) return;
  const next = new Set(pinned.value);
  next.add(group);
  pinned.value = next;
  void run("select", group, node);
}

/** b34 (D-24): a group is itself a selectable node inside its parent group.
 *  In global AND rule mode walk the active chain from GLOBAL — GLOBAL stays
 *  the routing root even when hidden (D-15 hides it from DISPLAY only); in
 *  direct mode no group is in effect at all. b46: rule mode must resolve
 *  GLOBAL as parent so top-level groups stay clickable. */
function computeGroupParent(data: ProxyGroups, name: string): string {
  if (mode.value === "direct") return "";
  let parent = "GLOBAL";
  const seen = new Set<string>();
  while (data[parent] && !seen.has(parent)) {
    seen.add(parent);
    const current = data[parent].current;
    if (current === name) return parent;
    if (!current || !data[current]) break;
    parent = current;
  }
  if (data.GLOBAL && data.GLOBAL.selectable !== false && data.GLOBAL.nodes.includes(name)) {
    return "GLOBAL";
  }
  return (
    Object.keys(data).find(
      (candidate) =>
        candidate !== name &&
        candidate !== "GLOBAL" &&
        data[candidate].selectable !== false &&
        data[candidate].nodes.includes(name),
    ) ?? ""
  );
}
/** Cache one pass over the groups: the header renders `groupParent` twice per
 *  card (`:class` + `:title`), which used to rescan every group each time. */
const groupParents = computed(() => {
  const data = groups.value;
  const out = new Map<string, string>();
  for (const name of Object.keys(data)) out.set(name, computeGroupParent(data, name));
  return out;
});
function groupParent(name: string): string {
  return groupParents.value.get(name) ?? "";
}
/** b34 (D-24): clicking a group card selects that group one level up — the
 *  same immediate switch as a node click, without expanding the parent first. */
function pickGroup(name: string): void {
  const parent = groupParent(name);
  const data = parent ? groups.value[parent] : undefined;
  if (!parent || !data || data.current === name) return;
  const next = new Set(pinned.value);
  next.add(name);
  pinned.value = next;
  void run("select", parent, name);
}

/** b27 (D-13): expand/collapse state per group. */
function isExpanded(name: string): boolean {
  return expanded.value.has(name);
}
function toggleGroup(name: string): void {
  const next = new Set(expanded.value);
  if (!next.delete(name)) next.add(name);
  expanded.value = next;
}
function allExpanded(): boolean {
  return groupNames.value.length > 0 && groupNames.value.every((n) => expanded.value.has(n));
}
/** b27 (D-13): "所有代理" toggles every group between expanded and collapsed. */
function toggleAllGroups(): void {
  expanded.value = allExpanded() ? new Set() : new Set(groupNames.value);
}

// Viewing the host never changes the launch configuration or the active runtime.
const view = ref<"workspace" | "host">("workspace");
const hostStatus = ref<Awaited<ReturnType<typeof usage.hostProxyStatus>> | null>(null);
const current = computed(() => {
  const snap = runtime.runtimeSnapshot;
  return runtime.workspace && runtime.runtimeId && snap && runtime.freshness !== "stale" && !snap.stale && snap.state === "running"
    && snap.runtime_id === runtime.runtimeId && snap.config?.workspace === runtime.workspace
    && snap.config.network === runtime.launch.network ? snap : null;
});
// A stale channel is still associated with this workspace. It grants no
// container controls, and core readiness does not establish channel health.
const associated = computed(() => {
  const snap = runtime.runtimeSnapshot;
  return runtime.launch.network === "host_proxy" && snap?.config?.network === "host_proxy"
    && snap.runtime_id === runtime.runtimeId && snap.config.workspace === runtime.workspace;
});
const viewingHost = computed(() => view.value === "host" || associated.value);
const proxyTarget = computed(() => {
  const snap = current.value;
  if (viewingHost.value || snap?.config.network !== "proxy") return null;
  return JSON.stringify([runtime.workspace, snap.runtime_id, snap.container_id]);
});
watch([viewingHost, () => runtime.workspace, () => runtime.runtimeId], ([host], _, onCleanup) => {
  hostStatus.value = null;
  if (!host) return;
  let valid = true;
  let pending = false;
  async function refresh() {
    if (pending) return;
    pending = true;
    try {
      const result = await usage.hostProxyStatus();
      if (valid) hostStatus.value = result;
    } catch {
      if (valid) hostStatus.value = null;
    } finally {
      pending = false;
    }
  }
  void refresh();
  const timer = window.setInterval(refresh, 3000);
  onCleanup(() => { valid = false; window.clearInterval(timer); });
}, { immediate: true, flush: "sync" });

let disposed = false;
onBeforeUnmount(() => { disposed = true; generation++; });

watch(
  proxyTarget,
  (target) => {
    generation++;
    busy.value = false;
    loaded.value = false;
    groups.value = {};
    latency.value = {};
    expanded.value = new Set();
    pinned.value = new Set();
    mode.value = "rule";
    tun.value = false;
    tunDefaultApplied = generation > 1; // switching views must never change the exit
    systemProxy.value = false;
    error.value = "";
    if (target) void load();
  },
  { immediate: true, flush: "sync" },
);

async function run(action: ProxyAction, group = "", node = "", value = ""): Promise<ProxyNodesResult | undefined> {
  if (disposed || !proxyTarget.value || busy.value) return undefined;
  const epoch = generation;
  busy.value = true;
  error.value = "";
  try {
    const result = await usage.proxyNodes(runtime.workspace, runtime.runtimeId, action, group, node, value);
    if (epoch !== generation) return undefined;
    if (result.groups) {
      loaded.value = true;
      groups.value = result.groups;
      latency.value = {};
    }
    if (action === "select" && groups.value[group]) groups.value[group].current = node;
    if (action === "delay") {
      latency.value[nodeKey(group, node)] =
        typeof result.delay === "number" ? `${result.delay} ms` : t("usage.nodes.timeout");
    }
    if (action === "delay-all" && result.delays) {
      for (const [nodeName, ms] of Object.entries(result.delays)) {
        latency.value[nodeKey(group, nodeName)] =
          typeof ms === "number" ? `${ms} ms` : t("usage.nodes.timeout");
      }
    }
    if (action === "mode" && result.mode) mode.value = result.mode;
    if (action === "tun" && typeof result.tun === "boolean") tun.value = result.tun;
    if (action === "system-proxy" && typeof result.system_proxy === "boolean") {
      systemProxy.value = result.system_proxy;
    }
    return result;
  } catch (e) {
    if (epoch === generation) {
      error.value = (e as { message?: string })?.message || String(e);
      if (action === "list") {
        groups.value = {};
        loaded.value = false;
      }
    }
    return undefined;
  } finally {
    if (epoch === generation) busy.value = false;
  }
}

/** Refresh button: groups plus the outbound-mode / TUN / system-proxy state.
 *  b35 (D-25): opening the proxy panel defaults TUN ON — if the first read
 *  reports it off (e.g. a leftover runtime toggle), turn it on once so the
 *  container's outbound rides the transparent proxy by default. The default
 *  is applied only once per panel lifetime: a later refresh must not override
 *  the user's explicit TUN-off choice. A failed read is left alone. */
async function load(): Promise<void> {
  const epoch = generation;
  if (!(await run("list")) || epoch !== generation) return;
  await run("mode");
  if (epoch !== generation) return;
  const tunState = await run("tun");
  if (epoch !== generation) return;
  if (!tunDefaultApplied && tunState) {
    tunDefaultApplied = true;
    if (tunState.tun === false) await run("tun", "", "", "true");
  }
  if (epoch === generation) await run("system-proxy");
}

function setMode(next: OutboundMode): void {
  if (next === mode.value) return;
  void run("mode", "", "", next);
}

/** b28 (D-14): one-shot auto-select — when the proxy is enabled, test the
 *  effective group and switch to its lowest-latency node, unless the user has
 *  manually pinned that group. */
async function autoSelectLowest(): Promise<void> {
  const group = effectiveGroup.value;
  if (!group || pinned.value.has(group)) return;
  const data = groups.value[group];
  if (!data || data.selectable === false) return;
  const epoch = generation;
  const result = await run("delay-all", group);
  if (epoch !== generation || !result?.delays) return;
  let best: string | null = null;
  let bestMs = Infinity;
  for (const [node, ms] of Object.entries(result.delays)) {
    if (typeof ms === "number" && ms < bestMs) {
      bestMs = ms;
      best = node;
    }
  }
  if (best && best !== data.current) await run("select", group, best);
}

async function setTun(enabled: boolean): Promise<void> {
  if (enabled === tun.value) return;
  // An explicit user choice retires the default-on rule for this panel.
  tunDefaultApplied = true;
  const epoch = generation;
  const result = await run("tun", "", "", enabled ? "true" : "false");
  if (epoch === generation && enabled && result) await autoSelectLowest();
}

/** b22b: toggles container http_proxy for NEW sessions (running ones keep their env). */
async function setSystemProxy(enabled: boolean): Promise<void> {
  if (enabled === systemProxy.value) return;
  const epoch = generation;
  const result = await run("system-proxy", "", "", enabled ? "true" : "false");
  if (epoch === generation && enabled && result) await autoSelectLowest();
}

</script>
<template>
  <div role="group" class="proxy-view" :aria-label="t('usage.nodes.view')">
    <button type="button" class="ui-button view-workspace" :aria-pressed="view === 'workspace'"
      @click="view = 'workspace'">{{ t("usage.nodes.follow") }}</button>
    <button type="button" class="ui-button view-host" :aria-pressed="view === 'host'"
      @click="view = 'host'">{{ t("settings.proxy.name") }}</button>
  </div>
  <p v-if="viewingHost" role="status">
    {{ t("settings.proxy.name") }} · {{ t(`settings.proxy.${hostStatus?.phase ?? "unknown"}`) }}
    {{ hostStatus?.phase === "ready" ? hostStatus.version : "" }}
    <span v-if="associated && (!current || hostStatus?.phase === 'disabled')" class="workspace-outage">
      {{ t("usage.nodes.linkInterrupted") }}
    </span>
  </p>
  <p v-else-if="current?.config.network === 'direct'" class="dim">{{ t("onboarding.net.direct") }}</p>
  <section v-else-if="proxyTarget" class="proxy-nodes">
    <div class="nodes-head">
      <h3>{{ t("usage.nodes.title") }}</h3>
      <button class="ui-button" :disabled="busy" @click="load">{{ t(busy ? "usage.nodes.loading" : "usage.nodes.list") }}</button>
      <button v-if="loaded && groupNames.length" class="ui-button" :aria-expanded="allExpanded() ? 'true' : 'false'" @click="toggleAllGroups">{{ t(allExpanded() ? "usage.nodes.collapseAll" : "usage.nodes.expandAll") }}</button>
    </div>
    <div v-if="loaded && !groupNames.length" class="proxy-not-configured">
      <p class="dim">{{ t("usage.nodes.proxyNotConfigured") }}</p>
      <p class="dim">{{ t("usage.nodes.proxyNotConfiguredHint") }}</p>
    </div>

    <div v-if="loaded" class="proxy-controls">
      <div class="control">
        <span class="control-label">{{ t("usage.nodes.mode") }}</span>
        <div class="mode-control" role="group" :aria-label="t('usage.nodes.mode')"
          :title="t('usage.nodes.modeHint')">
          <button
            v-for="m in MODES"
            :key="m"
            type="button"
            class="mode-option"
            :class="{ active: mode === m }"
            :aria-pressed="mode === m ? 'true' : 'false'"
            :disabled="busy"
            @click="setMode(m)"
          >{{ t(`usage.nodes.mode.${m}`) }}</button>
        </div>
      </div>
      <button
        type="button"
        class="tun-switch"
        role="switch"
        :aria-checked="tun ? 'true' : 'false'"
        :disabled="busy"
        @click="setTun(!tun)"
      >
        <span class="switch-track" aria-hidden="true"><span class="switch-thumb" /></span>
        <span>{{ t("usage.nodes.tun") }}</span>
      </button>
      <button
        type="button"
        class="tun-switch system-proxy-switch"
        role="switch"
        :aria-checked="systemProxy ? 'true' : 'false'"
        :title="t('usage.nodes.systemProxyHint')"
        :disabled="busy"
        @click="setSystemProxy(!systemProxy)"
      >
        <span class="switch-track" aria-hidden="true"><span class="switch-thumb" /></span>
        <span>{{ t("usage.nodes.systemProxy") }}</span>
      </button>
    </div>

    <div v-if="groupNames.length" class="group-cards">
      <section
        v-for="name in groupNames"
        :key="name"
        class="group-card"
        :class="{ 'is-effective': name === effectiveGroup }"
        :data-group="name"
        :aria-current="name === effectiveGroup ? 'true' : undefined"
      >
        <header
          class="group-head"
          :class="{ 'can-pick': groupParent(name) }"
          :title="groupParent(name) ? t('usage.nodes.selectGroup') : undefined"
          @click="pickGroup(name)"
        >
          <button class="group-toggle" type="button" :aria-expanded="isExpanded(name) ? 'true' : 'false'" :aria-label="t('usage.nodes.toggle')" @click.stop="toggleGroup(name)">
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path :d="isExpanded(name) ? 'M3 4.5 6 8l3-3.5' : 'M4.5 2.5 8 6l-3.5 3.5'" /></svg>
          </button>
          <h4>{{ name }}</h4>
          <span v-if="name === effectiveGroup" class="effective-tag">{{ t("usage.nodes.effective") }}</span>
          <span v-if="groups[name].current" class="current-node node-name">{{ groups[name].current }}</span>
          <button class="ui-button sm" :disabled="busy" @click.stop="run('delay-all', name)">{{ t("usage.nodes.delayAll") }}</button>
        </header>
        <p v-if="groups[name].selectable === false" class="dim group-note">{{ t("usage.nodes.automatic") }}</p>

        <!-- Nodes in two columns; click a row to switch immediately. -->
        <ul v-if="isExpanded(name)" class="node-grid">
          <li
            v-for="node in groups[name].nodes"
            :key="node"
            class="node-row"
            :class="{ current: node === groups[name].current, locked: groups[name].selectable === false }"
            :aria-disabled="groups[name].selectable === false ? 'true' : undefined"
            @click="pickNode(name, node)"
          >
            <span class="node-name">{{ node }}</span>
            <span class="node-delay">{{ delayLabel(name, node) }}</span>
            <button class="ui-button sm" :disabled="busy" @click.stop="run('delay', name, node)">{{ t("usage.nodes.delay") }}</button>
          </li>
        </ul>
      </section>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.proxy-nodes { display: grid; gap: 12px; min-width: 0; }
.workspace-outage { display: block; }
.proxy-view, .nodes-head { display: flex; align-items: center; gap: 12px; }
.nodes-head h3 { margin: 0; }
.proxy-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 12px 20px; }
.control { display: flex; align-items: center; gap: 8px; }
.control-label { color: var(--text-muted); font-size: var(--font-sm); }
.mode-control { display: inline-flex; border: var(--border-w) solid var(--border);
  border-radius: var(--radius-sm); overflow: hidden; }
.mode-option { border: 0; background: transparent; color: inherit; cursor: pointer;
  padding: var(--space-1) var(--space-3); font: inherit; }
.mode-option + .mode-option { border-left: var(--border-w) solid var(--border); }
.mode-option.active { background: var(--accent); color: var(--accent-fg); }
.mode-option:disabled { cursor: default; opacity: 0.6; }
.tun-switch { display: inline-flex; align-items: center; gap: 8px; border: 0;
  background: transparent; color: inherit; font: inherit; cursor: pointer; padding: 0; }
.tun-switch:disabled { cursor: default; opacity: 0.6; }
.switch-track { width: 34px; height: 18px; border-radius: 9px; background: var(--border);
  display: inline-flex; align-items: center; padding: 2px; transition: background 0.15s; }
.tun-switch[aria-checked="true"] .switch-track { background: var(--accent); }
.switch-thumb { width: 14px; height: 14px; border-radius: 50%; background: var(--surface);
  transition: transform 0.15s; }
.tun-switch[aria-checked="true"] .switch-thumb { transform: translateX(16px); }
.group-cards { display: grid; gap: 10px; }
.group-card { display: grid; gap: 8px; padding: var(--space-3);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-md);
  background: var(--surface); }
.group-card.is-effective { border-color: var(--accent); background: var(--accent-soft); }
.group-toggle { border: 0; background: transparent; color: inherit; cursor: pointer;
  padding: 0; display: inline-flex; align-items: center; flex: 0 0 auto; }
.group-head { display: flex; align-items: center; gap: 10px; min-width: 0; }
.group-head.can-pick { cursor: pointer; }
.group-head h4 { margin: 0; font-size: var(--font-sm); color: var(--text-muted);
  text-transform: uppercase; letter-spacing: 0.5px; }
.effective-tag { padding: 1px 6px; border-radius: var(--radius-sm);
  background: var(--accent); color: var(--accent-fg); font-size: var(--font-sm); }
.current-node { margin-left: auto; font-weight: 600; }
.group-note { margin: 0; }
.node-grid { list-style: none; margin: 0; padding: 0;
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 10px; }
.node-row { display: flex; align-items: center; gap: 8px; min-width: 0;
  padding: var(--space-1) var(--space-2); border: var(--border-w) solid var(--border);
  border-radius: var(--radius-sm); cursor: pointer; }
.node-row.locked { cursor: default; }
.node-row.current { border-color: var(--accent); background: var(--surface-2); }
.node-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.node-delay { margin-left: auto; color: var(--text-muted); font-size: var(--font-sm);
  font-variant-numeric: tabular-nums; }
.dim { color: var(--text-muted); font-size: var(--font-sm); }
</style>
