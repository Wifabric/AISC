<script setup lang="ts">
/**
 * b21: clash-verge-style simplified proxy panel.
 * Every proxy group is its own card; clicking a node switches that group
 * immediately (PUT through the usage store) — no「作用组下拉 + 使用节点」step.
 * On open, the group that is actually in effect is highlighted using mihomo
 * /proxies `now` semantics (GLOBAL.now), never the alphabetically-first GLOBAL.
 * All ipc still goes through the usage store (F-A01 layer contract).
 */
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import type { ProxyGroups } from "../../lib/ipc";
import { useRuntimeStore } from "../../stores/runtime";
import { useUsageStore } from "../../stores/usage";
const { t } = useI18n();
const runtime = useRuntimeStore();
const usage = useUsageStore();
const groups = ref<ProxyGroups>({});
const busy = ref(false);
const loaded = ref(false);
const error = ref("");
/** Latency per group+node, tested on demand. */
const latency = ref<Record<string, string>>({});
let generation = 0;

const groupNames = computed(() => Object.keys(groups.value));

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
  void run("select", group, node);
}

watch(
  () => [runtime.workspace, runtime.runtimeId],
  () => {
    generation++;
    busy.value = false;
    loaded.value = false;
    groups.value = {};
    latency.value = {};
    error.value = "";
  },
);

async function run(action: "list" | "select" | "delay", group = "", node = "") {
  if (!runtime.workspace || !runtime.runtimeId || busy.value) return;
  const epoch = generation;
  busy.value = true;
  error.value = "";
  try {
    const result = await usage.proxyNodes(runtime.workspace, runtime.runtimeId, action, group, node);
    if (epoch !== generation) return;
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
  } catch (e) {
    if (epoch === generation) {
      error.value = (e as { message?: string })?.message || String(e);
      if (action === "list") {
        groups.value = {};
        loaded.value = false;
      }
    }
  } finally {
    if (epoch === generation) busy.value = false;
  }
}
</script>
<template>
  <section v-if="runtime.runtimeId && runtime.workspace" class="proxy-nodes">
    <div class="nodes-head">
      <h3>{{ t("usage.nodes.title") }}</h3>
      <button class="ui-button" :disabled="busy" @click="run('list')">{{ t(busy ? "usage.nodes.loading" : "usage.nodes.list") }}</button>
    </div>
    <p v-if="loaded && !groupNames.length">{{ t("usage.nodes.empty") }}</p>

    <div v-if="groupNames.length" class="group-cards">
      <section
        v-for="name in groupNames"
        :key="name"
        class="group-card"
        :class="{ 'is-effective': name === effectiveGroup }"
        :data-group="name"
        :aria-current="name === effectiveGroup ? 'true' : undefined"
      >
        <header class="group-head">
          <h4>{{ name }}</h4>
          <span v-if="name === effectiveGroup" class="effective-tag">{{ t("usage.nodes.effective") }}</span>
          <span v-if="groups[name].current" class="current-node node-name">{{ groups[name].current }}</span>
        </header>
        <p v-if="groups[name].selectable === false" class="dim group-note">{{ t("usage.nodes.automatic") }}</p>

        <!-- Nodes in two columns; click a row to switch immediately. -->
        <ul class="node-grid">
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
.nodes-head { display: flex; align-items: center; gap: 12px; }
.nodes-head h3 { margin: 0; }
.group-cards { display: grid; gap: 10px; }
.group-card { display: grid; gap: 8px; padding: var(--space-3);
  border: var(--border-w) solid var(--border); border-radius: var(--radius-md);
  background: var(--surface); }
.group-card.is-effective { border-color: var(--accent); background: var(--accent-soft); }
.group-head { display: flex; align-items: center; gap: 10px; min-width: 0; }
.group-head h4 { margin: 0; font-size: var(--font-sm); color: var(--text-muted);
  text-transform: uppercase; letter-spacing: 0.5px; }
.effective-tag { padding: 1px 6px; border-radius: var(--radius-sm);
  background: var(--accent); color: var(--accent-contrast, #fff); font-size: var(--font-sm); }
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
