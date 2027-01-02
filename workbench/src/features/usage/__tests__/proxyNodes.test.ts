/**
 * b21: clash-verge-style proxy panel — every Selector group is its own card,
 * clicking a node switches that group immediately (PUT), and the panel opens
 * highlighting the group that is actually in effect (mihomo /proxies `now`
 * semantics) instead of the alphabetically-first built-in GLOBAL.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import type { ProxyGroups } from "../../../lib/ipc";
import ProxyNodes from "../ProxyNodes.vue";

// GLOBAL is inserted first and sorts first alphabetically. Its `now` points at
// the chained Selector group, so that group is the effective one.
const GROUPS: ProxyGroups = {
  GLOBAL: {
    current: "Selector",
    nodes: ["Selector", "Auto", "HK-01", "JP-02", "US-03", "SG-04"],
    selectable: true,
  },
  Auto: { current: "US-03", nodes: ["US-03", "SG-04"], selectable: false },
  Selector: { current: "HK-01", nodes: ["HK-01", "JP-02"], selectable: true },
};

const mockIpc = vi.hoisted(() => ({
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  proxyNodes: vi.fn(),
  hostProxyStatus: vi.fn(),
  networkSubscriptionShow: vi.fn(),
  networkSubscriptionImport: vi.fn(),
  networkSubscriptionImportFile: vi.fn(),
  networkSubscriptionRefresh: vi.fn(),
  networkSubscriptionClear: vi.fn(),
  usageOverview: vi.fn(),
}));

vi.mock("../../../lib/ipc", () => mockIpc);
vi.mock("@tauri-apps/plugin-dialog", () => ({
  confirm: vi.fn().mockResolvedValue(true),
  open: vi.fn(),
  save: vi.fn(),
}));
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));
vi.mock("@tauri-apps/api/window", () => ({
  getCurrentWindow: vi.fn(() => ({
    isFocused: vi.fn().mockResolvedValue(true),
    isMinimized: vi.fn().mockResolvedValue(false),
  })),
}));

async function mountLoaded() {
  setActivePinia(createPinia());
  const runtime = useRuntimeStore();
  runtime.workspace = "/ws";
  runtime.runtimeId = "rid";
  runtime.launch.network = "proxy";
  runtime.runtimeSnapshot = {
    runtime_id: "rid", state: "running", stale: false,
    config: { workspace: "/ws", network: "proxy" },
  } as never;
  const tab = mount(ProxyNodes, { global: { plugins: [i18n] } });
  // b27 (D-16): the panel auto-loads on mount; flush so the groups populate.
  await flushPromises();
  return tab;
}

function card(tab: Awaited<ReturnType<typeof mountLoaded>>, group: string) {
  return tab.find(`.group-card[data-group="${group}"]`);
}

async function expandGroup(
  tab: Awaited<ReturnType<typeof mountLoaded>>,
  group: string,
) {
  const head = card(tab, group).find(".group-head");
  expect(head.exists(), `group card ${group}`).toBe(true);
  await head.find(".group-toggle").trigger("click");
  await flushPromises();
}

async function clickNode(
  tab: Awaited<ReturnType<typeof mountLoaded>>,
  group: string,
  node: string,
) {
  const row = card(tab, group)
    .findAll(".node-row")
    .find((li) => li.text().includes(node));
  expect(row, `node row ${group}/${node}`).toBeTruthy();
  await row!.trigger("click");
  await flushPromises();
  return row!;
}

describe("ProxyNodes (b21 clash-verge panel)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      return { delay: 123 };
    });
  });

  it("does not query container nodes for a direct, host or unverified workspace", async () => {
    setActivePinia(createPinia());
    const runtime = useRuntimeStore();
    runtime.workspace = "/ws";
    runtime.runtimeId = "rid";
    const tab = mount(ProxyNodes, { global: { plugins: [i18n] } });
    await flushPromises();
    runtime.launch.network = "host_proxy";
    runtime.runtimeId = "host";
    await flushPromises();
    runtime.launch.network = "proxy";
    runtime.runtimeId = "unverified";
    await flushPromises();
    expect(mockIpc.proxyNodes).not.toHaveBeenCalled();
    tab.unmount();
  });

  it("refreshes another window's changes and shows an interrupted link independently of the core", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    setActivePinia(createPinia());
    const runtime = useRuntimeStore();
    runtime.workspace = "/ws";
    runtime.runtimeId = "rid";
    runtime.launch.network = "host_proxy";
    runtime.runtimeSnapshot = {
      runtime_id: "rid", state: "running", stale: false,
      config: { workspace: "/ws", image: "test", network: "host_proxy", scope: "project" },
      owner: "workbench", config_fingerprint: "fixture", registry_state: "registered",
      container_name: "fixture", container_id: "cid", observed_at: "2026-12-01T00:00:00Z",
    };
    mockIpc.hostProxyStatus.mockResolvedValueOnce({ phase: "ready", version: "core-a" })
      .mockResolvedValueOnce({ phase: "disabled" })
      .mockResolvedValueOnce({ phase: "ready", version: "core-b" });
    const tab = mount(ProxyNodes, { global: { plugins: [i18n] } });
    try {
      await flushPromises();
      expect(tab.text()).toContain("core-a");
      runtime.runtimeSnapshot!.stale = true;
      await vi.advanceTimersByTimeAsync(3000);
      expect(tab.text()).toContain(i18n.global.t("settings.proxy.disabled"));
      expect(tab.text()).toContain(i18n.global.t("usage.nodes.linkInterrupted"));
      await vi.advanceTimersByTimeAsync(3000);
      expect(tab.text()).toContain("core-b");
      expect(tab.text()).toContain(i18n.global.t("usage.nodes.linkInterrupted"));
      runtime.runtimeSnapshot!.stale = false;
      await flushPromises();
      expect(tab.text()).not.toContain(i18n.global.t("usage.nodes.linkInterrupted"));
      expect(mockIpc.proxyNodes).not.toHaveBeenCalled();
    } finally {
      tab.unmount();
      vi.useRealTimers();
    }
  });

  it("views the host without changing a direct workspace or accepting late host results", async () => {
    setActivePinia(createPinia());
    const runtime = useRuntimeStore();
    runtime.workspace = "/ws";
    runtime.runtimeId = "rid";
    runtime.launch.network = "direct";
    let finish!: (result: unknown) => void;
    mockIpc.hostProxyStatus.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const tab = mount(ProxyNodes, { global: { plugins: [i18n] } });
    await tab.get(".view-host").trigger("click");
    expect(mockIpc.hostProxyStatus).toHaveBeenCalledTimes(1);
    await tab.get(".view-workspace").trigger("click");
    finish({ phase: "ready", version: "old-core" });
    await flushPromises();
    expect(tab.text()).not.toContain("old-core");
    mockIpc.hostProxyStatus.mockResolvedValueOnce({ phase: "ready", version: "new-core" });
    await tab.get(".view-host").trigger("click");
    await flushPromises();
    expect(tab.text()).toContain("new-core");
    expect(runtime.launch.network).toBe("direct");
    expect(mockIpc.proxyNodes).not.toHaveBeenCalled();
    tab.unmount();
  });

  it("drops a delayed node list and never controls the old runtime after switching", async () => {
    let finish!: (result: unknown) => void;
    mockIpc.proxyNodes.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const tab = await mountLoaded();
    const runtime = useRuntimeStore();
    runtime.workspace = "/other";
    runtime.runtimeId = "other";
    runtime.launch.network = "direct";
    finish({ groups: structuredClone(GROUPS) });
    await flushPromises();
    expect(tab.find(".group-card").exists()).toBe(false);
    expect(mockIpc.proxyNodes).toHaveBeenCalledTimes(1);
    tab.unmount();
  });

  it("does not keep controls active after an unverified poll", async () => {
    const tab = await mountLoaded();
    const runtime = useRuntimeStore();
    runtime.freshness = "stale";
    await flushPromises();
    expect(tab.find(".group-card").exists()).toBe(false);
    tab.unmount();
  });

  it("keeps the first list error visible and lets the user retry", async () => {
    mockIpc.proxyNodes.mockRejectedValueOnce(new Error("incompatible CLI"));
    const tab = await mountLoaded();
    expect(tab.get('[role="alert"]').text()).toContain("incompatible CLI");
    await tab.get(".nodes-head button").trigger("click");
    await flushPromises();
    expect(card(tab, "Selector").exists()).toBe(true);
    tab.unmount();
  });

  it("renders every group as its own card and hides GLOBAL in rule mode", async () => {
    const tab = await mountLoaded();

    // GLOBAL is hidden in rule mode; every other group gets its own card.
    expect(tab.findAll(".group-card").map((c) => c.attributes("data-group"))).toEqual([
      "Auto",
      "Selector",
    ]);

    // Effective group follows GLOBAL.now (= Selector), not the alphabetical GLOBAL.
    const effective = tab.findAll(".group-card.is-effective");
    expect(effective).toHaveLength(1);
    expect(effective[0].attributes("data-group")).toBe("Selector");
    expect(effective[0].attributes("aria-current")).toBe("true");
    tab.unmount();
  });

  it("highlights the current node inside each group card", async () => {
    const tab = await mountLoaded();

    await expandGroup(tab, "Selector");
    await expandGroup(tab, "Auto");
    expect(card(tab, "Selector").find(".node-row.current").text()).toContain("HK-01");
    expect(card(tab, "Auto").find(".node-row.current").text()).toContain("US-03");
    tab.unmount();
  });

  it("switches immediately when a node is clicked, with no 使用节点 button or group dropdown", async () => {
    const tab = await mountLoaded();

    // The two-step control is gone entirely.
    expect(tab.find("select").exists()).toBe(false);
    expect(tab.findAll("input[type=radio]")).toHaveLength(0);
    expect(tab.findAll("button").some((b) => b.text() === "使用节点")).toBe(false);

    // A plain node click performs the PUT through the usage store.
    await expandGroup(tab, "Selector");
    await clickNode(tab, "Selector", "JP-02");
    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "select",
      "Selector",
      "JP-02",
      "",
    );

    // The highlight follows the real switch.
    expect(card(tab, "Selector").find(".node-row.current").text()).toContain("JP-02");
    tab.unmount();
  });

  it("does not switch nodes in an automatic (non-selectable) group", async () => {
    const tab = await mountLoaded();

    await expandGroup(tab, "Auto");
    await clickNode(tab, "Auto", "SG-04");
    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith(
      "/ws",
      "rid",
      "select",
      "Auto",
      "SG-04",
    );
    tab.unmount();
  });

  it("keeps per-node latency testing, which never triggers a switch", async () => {
    const tab = await mountLoaded();

    await expandGroup(tab, "Selector");
    const row = card(tab, "Selector")
      .findAll(".node-row")
      .find((li) => li.text().includes("JP-02"))!;
    await row.find("button").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "delay",
      "Selector",
      "JP-02",
      "",
    );
    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith(
      "/ws",
      "rid",
      "select",
      "Selector",
      "JP-02",
      "",
    );
    expect(row.text()).toContain("123 ms");
    tab.unmount();
  });
});

describe("ProxyNodes (b22a outbound mode + TUN)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      return { delay: 123 };
    });
  });

  function modeButton(tab: Awaited<ReturnType<typeof mountLoaded>>, label: string) {
    const button = tab.findAll(".mode-option").find((b) => b.text() === label);
    expect(button, `mode option ${label}`).toBeTruthy();
    return button!;
  }

  it("reads the current outbound mode and TUN state when the list loads", async () => {
    const tab = await mountLoaded();

    // 出站模式 default visible label is the rule option; TUN comes from /configs.
    expect(tab.find(".mode-option.active").text()).toBe("规则");
    expect(tab.find('[role="switch"]').attributes("aria-checked")).toBe("true");
    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "mode", "", "", "");
    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "tun", "", "", "");
    tab.unmount();
  });

  it("switches outbound mode and sends the chosen value", async () => {
    const tab = await mountLoaded();

    await modeButton(tab, "全局").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "mode",
      "",
      "",
      "global",
    );
    expect(tab.find(".mode-option.active").text()).toBe("全局");
    tab.unmount();
  });

  it("toggles TUN off and sends the boolean value", async () => {
    const tab = await mountLoaded();

    const toggle = tab.find('[role="switch"]');
    expect(toggle.attributes("aria-checked")).toBe("true");
    await toggle.trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "tun",
      "",
      "",
      "false",
    );
    expect(tab.find('[role="switch"]').attributes("aria-checked")).toBe("false");
    tab.unmount();
  });
});

describe("ProxyNodes (b22c 测全部组内延迟)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "delay-all") {
        return { group: "Selector", delays: { "HK-01": 88, "JP-02": 156 } };
      }
      return { delay: 123 };
    });
  });

  function delayAllButton(tab: Awaited<ReturnType<typeof mountLoaded>>, group: string) {
    const button = card(tab, group).findAll("button").find((b) => b.text() === "测全部");
    expect(button, `测全部 button in ${group}`).toBeTruthy();
    return button!;
  }

  it("gives every group card its own 测全部 button", async () => {
    const tab = await mountLoaded();

    for (const name of ["Auto", "Selector"]) {
      expect(delayAllButton(tab, name)).toBeTruthy();
    }
    tab.unmount();
  });

  it("tests the whole group once and merges every node delay into the labels", async () => {
    const tab = await mountLoaded();

    await expandGroup(tab, "Selector");
    await delayAllButton(tab, "Selector").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "delay-all",
      "Selector",
      "",
      "",
    );
    const labels = card(tab, "Selector").findAll(".node-delay").map((e) => e.text());
    expect(labels).toEqual(["88 ms", "156 ms"]);
    tab.unmount();
  });

  it("shows the timeout label for nodes the batch could not measure", async () => {
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "delay-all") {
        return { group: "Selector", delays: { "HK-01": 88, "JP-02": null } };
      }
      return { delay: 123 };
    });
    const tab = await mountLoaded();

    await expandGroup(tab, "Selector");
    await delayAllButton(tab, "Selector").trigger("click");
    await flushPromises();

    const labels = card(tab, "Selector").findAll(".node-delay").map((e) => e.text());
    expect(labels).toEqual(["88 ms", "连接超时"]);
    tab.unmount();
  });
});

describe("ProxyNodes (b22b 系统代理)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "system-proxy") return { system_proxy: value ? value === "true" : true };
      return { delay: 123 };
    });
  });

  function systemSwitch(tab: Awaited<ReturnType<typeof mountLoaded>>) {
    const button = tab.find(".system-proxy-switch");
    expect(button.exists(), "system proxy switch").toBe(true);
    return button;
  }

  it("reads the container system-proxy state when the list loads", async () => {
    const tab = await mountLoaded();

    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "system-proxy", "", "", "");
    expect(systemSwitch(tab).attributes("aria-checked")).toBe("true");

    // A distinct control from TUN: container http_proxy for new CLI sessions.
    expect(tab.findAll('[role="switch"]')).toHaveLength(2);
    expect(systemSwitch(tab).text()).toContain("系统代理");
    expect(systemSwitch(tab).attributes("title")).toContain("TUN");
    tab.unmount();
  });

  it("toggles the system proxy off and sends false", async () => {
    const tab = await mountLoaded();

    await systemSwitch(tab).trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "system-proxy",
      "",
      "",
      "false",
    );
    expect(systemSwitch(tab).attributes("aria-checked")).toBe("false");
    tab.unmount();
  });
});

describe("ProxyNodes (b27 collapse + auto-load + GLOBAL hide)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "system-proxy") return { system_proxy: value ? value === "true" : true };
      return { delay: 123 };
    });
  });

  it("auto-loads groups on mount without a manual refresh", async () => {
    const tab = await mountLoaded();
    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "list", "", "", "");
    expect(tab.findAll(".group-card")).toHaveLength(2); // Auto + Selector (GLOBAL hidden)
    tab.unmount();
  });

  it("collapses every group by default and expands them via 所有代理", async () => {
    const tab = await mountLoaded();

    // Collapsed: no node rows rendered, only the current node in each header.
    expect(tab.findAll(".node-row")).toHaveLength(0);
    expect(card(tab, "Selector").find(".group-head .current-node").text()).toContain("HK-01");

    // 所有代理 expands every group.
    const expandAll = tab.findAll("button").find((b) => b.text() === "所有代理")!;
    expect(expandAll).toBeTruthy();
    await expandAll.trigger("click");
    await flushPromises();
    expect(tab.findAll(".node-row").length).toBeGreaterThan(0);

    // Clicking again (now 折叠全部) collapses all.
    const collapseAll = tab.findAll("button").find((b) => b.text() === "折叠全部")!;
    expect(collapseAll).toBeTruthy();
    await collapseAll.trigger("click");
    await flushPromises();
    expect(tab.findAll(".node-row")).toHaveLength(0);
    tab.unmount();
  });

  it("shows GLOBAL only when outbound mode is global", async () => {
    const tab = await mountLoaded();

    // rule mode (default): GLOBAL hidden.
    expect(card(tab, "GLOBAL").exists()).toBe(false);

    const globalMode = tab.findAll(".mode-option").find((b) => b.text() === "全局")!;
    await globalMode.trigger("click");
    await flushPromises();

    expect(card(tab, "GLOBAL").exists()).toBe(true);
    tab.unmount();
  });
});

describe("ProxyNodes (b28 one-shot auto-select)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "system-proxy") return { system_proxy: value ? value === "true" : true };
      if (action === "delay-all") {
        return { group: "Selector", delays: { "HK-01": 156, "JP-02": 88 } };
      }
      return { delay: 123 };
    });
  });

  it("auto-selects the lowest-latency node when TUN is enabled", async () => {
    const tab = await mountLoaded();

    // TUN starts on; turn it off, then back on to trigger auto-select.
    const tun = tab.find('[role="switch"]');
    await tun.trigger("click");
    await flushPromises();
    await tun.trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "delay-all", "Selector", "", "");
    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "select", "Selector", "JP-02", "");
    tab.unmount();
  });

  it("does not auto-select a group the user manually pinned", async () => {
    const tab = await mountLoaded();

    await expandGroup(tab, "Selector");
    await clickNode(tab, "Selector", "JP-02");
    mockIpc.proxyNodes.mockClear();

    const tun = tab.find('[role="switch"]');
    await tun.trigger("click");
    await flushPromises();
    await tun.trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith("/ws", "rid", "delay-all", "Selector", "", "");
    tab.unmount();
  });
});

describe("ProxyNodes (b34 生效策略组可点选)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "select") return { selected: "x" };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "system-proxy") return { system_proxy: value ? value === "true" : true };
      return { delay: 123 };
    });
  });

  it("selects a group in its parent in global mode, without expanding it", async () => {
    const tab = await mountLoaded();

    // GLOBAL is the parent container only in global outbound mode (D-15).
    const globalMode = tab.findAll(".mode-option").find((b) => b.text() === "全局")!;
    await globalMode.trigger("click");
    await flushPromises();

    // Auto is not the active group (GLOBAL.now = Selector) and stays collapsed.
    expect(tab.findAll(".node-row")).toHaveLength(0);
    await card(tab, "Auto").find(".group-head").trigger("click");
    await flushPromises();

    // Group-level pick goes one level up (GLOBAL lists every group as a node).
    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "select",
      "GLOBAL",
      "Auto",
      "",
    );
    // The effective highlight follows the switch.
    expect(tab.findAll(".group-card.is-effective")[0].attributes("data-group")).toBe("Auto");
    tab.unmount();
  });

  it("selects a top-level group into GLOBAL in rule mode (b46)", async () => {
    const tab = await mountLoaded();
    mockIpc.proxyNodes.mockClear();

    // Auto's container is GLOBAL; rule mode hides GLOBAL from display but it
    // stays the routing root, so clicking must still switch the effective
    // group one level up.
    await card(tab, "Auto").find(".group-head").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws",
      "rid",
      "select",
      "GLOBAL",
      "Auto",
      "",
    );
    expect(tab.findAll(".group-card.is-effective")[0].attributes("data-group")).toBe("Auto");
    tab.unmount();
  });

  it("does not re-select the already-effective group in rule mode (b46)", async () => {
    const tab = await mountLoaded();
    mockIpc.proxyNodes.mockClear();

    // Selector is GLOBAL.now, so clicking its card in rule mode is a no-op.
    await card(tab, "Selector").find(".group-head").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith(
      "/ws",
      "rid",
      "select",
      "GLOBAL",
      "Selector",
      "",
    );
    tab.unmount();
  });

  it("does not re-select the already-effective group", async () => {
    const tab = await mountLoaded();

    const globalMode = tab.findAll(".mode-option").find((b) => b.text() === "全局")!;
    await globalMode.trigger("click");
    await flushPromises();

    // Selector is already GLOBAL.now, so clicking its card is a no-op.
    await card(tab, "Selector").find(".group-head").trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith(
      "/ws",
      "rid",
      "select",
      "GLOBAL",
      "Selector",
      "",
    );
    tab.unmount();
  });

  it("keeps the expand toggle and 测全部 from selecting the group", async () => {
    const tab = await mountLoaded();

    await card(tab, "Auto").find(".group-toggle").trigger("click");
    await flushPromises();
    await card(tab, "Auto")
      .findAll("button")
      .find((b) => b.text() === "测全部")!
      .trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith(
      "/ws",
      "rid",
      "select",
      "GLOBAL",
      "Auto",
      "",
    );
    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "delay-all", "Auto", "", "");
    tab.unmount();
  });
});

describe("ProxyNodes (b35 D-25 default TUN on)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("defaults TUN back on when opening the proxy panel reports it off", async () => {
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "mode") return { mode: value || "rule" };
      // mihomo reports TUN off (a leftover runtime toggle) — opening the panel
      // must default it back on.
      if (action === "tun") return { tun: value ? value === "true" : false };
      if (action === "system-proxy") return { system_proxy: false };
      return { delay: 123 };
    });

    const tab = await mountLoaded();

    expect(mockIpc.proxyNodes).toHaveBeenCalledWith("/ws", "rid", "tun", "", "", "true");
    expect(tab.find('[role="switch"]').attributes("aria-checked")).toBe("true");
    tab.unmount();
  });

  it("does not override a user's explicit TUN off on refresh", async () => {
    let tunOn = true;
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") {
        if (value) tunOn = value === "true";
        return { tun: tunOn };
      }
      if (action === "system-proxy") return { system_proxy: false };
      return { delay: 123 };
    });

    const tab = await mountLoaded();
    // The user explicitly turns TUN off...
    await tab.find('[role="switch"]').trigger("click");
    await flushPromises();
    expect(mockIpc.proxyNodes).toHaveBeenLastCalledWith(
      "/ws", "rid", "tun", "", "", "false",
    );

    // ...and a later refresh must not force the default back on.
    mockIpc.proxyNodes.mockClear();
    await tab.findAll("button").find((b) => b.text() === "刷新代理节点")!.trigger("click");
    await flushPromises();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith("/ws", "rid", "tun", "", "", "true");
    expect(tab.find('[role="switch"]').attributes("aria-checked")).toBe("false");
    tab.unmount();
  });

  it("leaves TUN on when mihomo already reports it enabled", async () => {
    mockIpc.proxyNodes.mockImplementation(async (_ws, _rid, action, _g, _n, value) => {
      if (action === "list") return { groups: structuredClone(GROUPS) };
      if (action === "mode") return { mode: value || "rule" };
      if (action === "tun") return { tun: value ? value === "true" : true };
      if (action === "system-proxy") return { system_proxy: false };
      return { delay: 123 };
    });

    const tab = await mountLoaded();

    expect(mockIpc.proxyNodes).not.toHaveBeenCalledWith("/ws", "rid", "tun", "", "", "true");
    expect(tab.find('[role="switch"]').attributes("aria-checked")).toBe("true");
    tab.unmount();
  });
});
