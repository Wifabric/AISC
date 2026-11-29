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
  const tab = mount(ProxyNodes, { global: { plugins: [i18n] } });
  const load = tab.findAll("button").find((b) => b.text().includes("刷新代理节点"));
  await load!.trigger("click");
  await flushPromises();
  return tab;
}

function card(tab: Awaited<ReturnType<typeof mountLoaded>>, group: string) {
  return tab.find(`.group-card[data-group="${group}"]`);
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

  it("renders every group as its own card and highlights the effective group from GLOBAL's now", async () => {
    const tab = await mountLoaded();

    // One card per returned group.
    expect(tab.findAll(".group-card").map((c) => c.attributes("data-group"))).toEqual([
      "GLOBAL",
      "Auto",
      "Selector",
    ]);

    // Effective group follows GLOBAL.now (= Selector), not the alphabetical GLOBAL.
    const effective = tab.findAll(".group-card.is-effective");
    expect(effective).toHaveLength(1);
    expect(effective[0].attributes("data-group")).toBe("Selector");
    expect(effective[0].attributes("aria-current")).toBe("true");
    expect(card(tab, "GLOBAL").classes()).not.toContain("is-effective");
    tab.unmount();
  });

  it("highlights the current node inside each group card", async () => {
    const tab = await mountLoaded();

    expect(card(tab, "Selector").find(".node-row.current").text()).toContain("HK-01");
    expect(card(tab, "Auto").find(".node-row.current").text()).toContain("US-03");
    expect(card(tab, "GLOBAL").find(".node-row.current").text()).toContain("Selector");
    tab.unmount();
  });

  it("switches immediately when a node is clicked, with no 使用节点 button or group dropdown", async () => {
    const tab = await mountLoaded();

    // The two-step control is gone entirely.
    expect(tab.find("select").exists()).toBe(false);
    expect(tab.findAll("input[type=radio]")).toHaveLength(0);
    expect(tab.findAll("button").some((b) => b.text() === "使用节点")).toBe(false);

    // A plain node click performs the PUT through the usage store.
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

    for (const name of ["GLOBAL", "Auto", "Selector"]) {
      expect(delayAllButton(tab, name)).toBeTruthy();
    }
    tab.unmount();
  });

  it("tests the whole group once and merges every node delay into the labels", async () => {
    const tab = await mountLoaded();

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
