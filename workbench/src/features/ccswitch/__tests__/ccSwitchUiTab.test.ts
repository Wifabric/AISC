/**
 * Stage 8e (CS-05/06): the cc-switch Provider UI tab.
 * Secret lifecycle is the point: the key lives in transient form state only,
 * is sent exactly once through the ipc channel, and is cleared immediately.
 */
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import GuidePane from "../../terminal/GuidePane.vue";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useCcSwitchUiStore } from "../../../stores/ccSwitchUi";
import { useToastStore } from "../../../stores/toast";
import { nextTick } from "vue";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import { useWorkspacesStore } from "../../../stores/workspaces";
import * as ipc from "../../../lib/ipc";
import CcSwitchUiTab from "../CcSwitchUiTab.vue";
import type { CcSwitchProvidersResult, ProviderStatus } from "../../../types";

vi.mock("../../../lib/ipc", () => ({
  logUiEvent: vi.fn().mockResolvedValue(undefined),
  ccSwitchProviders: vi.fn(),
  ccSwitchTemplates: vi.fn(),
  ccSwitchAdd: vi.fn(),
  ccSwitchEdit: vi.fn(),
  ccSwitchSwitch: vi.fn(),
  ccSwitchDelete: vi.fn(),
  ccSwitchFetchModels: vi.fn(),
  ccSwitchRouting: vi.fn(),
  getProviderStatus: vi.fn(),
  liveSessionConversations: vi.fn(),
  conversationRead: vi.fn(),
  createCodexThread: vi.fn(),
  pauseSessionInputs: vi.fn(() => () => {}),
  conversationPreflight: vi.fn(),
  openSession: vi.fn(),
  closeSession: vi.fn(),
  ackSessionExit: vi.fn().mockResolvedValue({}),
}));
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));
vi.mock("@tauri-apps/plugin-dialog", () => ({
  confirm: vi.fn().mockResolvedValue(true),
  message: vi.fn().mockResolvedValue(undefined),
}));

const RESULT = (ids: string[]): CcSwitchProvidersResult => ({
  agent: "claude",
  operation_id: "op-1",
  providers: ids.map((id, i) => ({
    id, name: id, app_type: "claude",
    base_url: `https://${id}.example`, model: "m",
    has_api_key: true, api_key_mask: "****abcd",
    is_current: i === 0,
  })),
});

function setup() {
  const s = useRuntimeStore();
  s.status = "ready";
  s.workspace = "C:\\ws";
  s.runtimeId = "11111111-2222-4333-8444-555555555555";
  return s;
}

/** R7: the native official subscription row (no base_url) as cc-switch keeps
 * one per agent, listed first like the real adapter's sort_index. */
function resultWithOfficial(): CcSwitchProvidersResult {
  return {
    agent: "claude",
    operation_id: "op-1",
    providers: [
      {
        id: "default", name: "default", app_type: "claude",
        base_url: "", model: "", has_api_key: false, api_key_mask: "",
        is_current: false,
      },
      {
        id: "deepseek", name: "deepseek", app_type: "claude",
        base_url: "https://deepseek.example", model: "m",
        has_api_key: true, api_key_mask: "****abcd", is_current: true,
      },
      {
        id: "zhipu", name: "zhipu", app_type: "claude",
        base_url: "https://zhipu.example", model: "m",
        has_api_key: false, api_key_mask: "", is_current: false,
      },
    ],
  };
}

function setTabState(s: ReturnType<typeof useRuntimeStore>, state: "idle" | "running" | "exited",
  agent: "claude" | "codex" | "bash" = "claude"): void {
  s.tabs = [{
    tabId: "tab-1", agent, title: agent, sessionId: "sess-1",
    sessionState: state, exit: null, savedTabId: null,
    tree: { kind: "pane", paneId: "pane-1", sessionType: agent },
    activePaneId: "pane-1",
    panes: { "pane-1": { sessionId: "sess-1", sessionState: state, exit: null } },
  }];
}

beforeEach(() => {
  setActivePinia(createPinia());
  i18n.global.locale.value = "zh-CN";
  vi.clearAllMocks();
  vi.mocked(ipc.ccSwitchRouting).mockReset();
  vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [] });
  vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["deepseek", "zhipu"]));
});

describe("CcSwitchUiTab (Stage 8e)", () => {
  it("edits the official Codex picker from its card without connection fields or a switch", async () => {
    setup();
    const snapshot = RESULT(["codex-official"]);
    snapshot.agent = "codex";
    Object.assign(snapshot.providers[0]!, { name: "Codex Official", app_type: "codex", base_url: "https://standby.example.test", has_api_key: false });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const saved = structuredClone(snapshot);
    Object.assign(saved.providers[0]!, {
      model: "account-model", compact_threshold: 45000,
      model_catalog: [{ model: "account-model", display_name: "Review", context_window: 60000 }],
    });
    vi.mocked(ipc.ccSwitchEdit).mockResolvedValue(saved);
    vi.mocked(ipc.ccSwitchFetchModels).mockResolvedValue({
      available: true, models: ["account-model"], message: "",
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.get(".card .name").text()).toBe("Codex Official"));
    await w.get(".card button[title='编辑']").trigger("click");
    expect(w.find('input[type="password"]').exists()).toBe(false);
    expect(w.text()).not.toContain("Base URL");
    await w.findAll("button").find(b => b.text().includes("拉取模型列表"))!.trigger("click");
    await vi.waitFor(() => expect(w.get("#pp-cat-candidates option").attributes("value")).toBe("account-model"));
    await w.get('input[list="pp-cat-candidates"]').setValue("account-model");
    await w.get(".mapping button.link").trigger("click");
    const cells = w.findAll(".cat-row input");
    await cells[0]!.setValue("account-model");
    await cells[1]!.setValue("Review");
    await cells[2]!.setValue("60000");
    await w.get('input[inputmode="numeric"]').setValue("45000");
    await w.get(".edit-page .head .primary").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchEdit).toHaveBeenCalled());
    expect(vi.mocked(ipc.ccSwitchEdit).mock.calls[0]!.slice(3)).toEqual([
      "codex-official", { patch: { model: "account-model", compact_threshold: 45000,
        model_catalog: { models: [{ model: "account-model", display_name: "Review", contextWindow: 60000 }] },
      } },
    ]);
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(false));
    await w.get(".card button[title='编辑']").trigger("click");
    expect(w.findAll<HTMLInputElement>(".cat-row input").map(cell => cell.element.value))
      .toEqual(["account-model", "Review", "60000"]);
    expect(w.get<HTMLInputElement>('input[inputmode="numeric"]').element.value).toBe("45000");
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it("loads the secret-free snapshot on mount (mask, current marker)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // PP (D-12): cards show icon/name/endpoint/badge (no key mask — the
    // desktop parity shape); the secret-free invariant stays: no raw key.
    expect(w.text()).not.toContain("sk-");
    w.unmount();
  });

  it("simple add sends preset+key once via the channel (PP edit page)", async () => {
    setTabState(setup(), "running");
    vi.mocked(ipc.ccSwitchAdd).mockResolvedValue(RESULT(["deepseek"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    await w.find("header .primary").trigger("click"); // 添加 → edit page
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    const key = w.find(".edit-page input[type='password']");
    (key.element as HTMLInputElement).value = "sk-very-secret-1";
    await key.trigger("input");
    await w.find(".edit-page .head .primary").trigger("click"); // save

    await vi.waitFor(() => expect(ipc.ccSwitchAdd).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchAdd).mock.calls[0]![3];
    // D-6.2: the manifest is codesome-led — codesome-v3 IS the default
    // selection of the add flow.
    expect(arg.mode).toBe("simple");
    expect(arg.id).toBe("codesome-v3");
    expect(arg.provider).toBe("codesome-v3");
    expect(arg.api_key).toBe("sk-very-secret-1");
    // Success closes the page back to the list.
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(false));
    w.unmount();
  });

  it("preset add sends the editable display name (R6 multi-instance)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchAdd).mockResolvedValue(RESULT(["codesome-v3-lite"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    await w.find("header .primary").trigger("click"); // 添加 → edit page
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    const nameField = w.findAll(".edit-page .field")
      .find((f) => f.find("span").exists() && f.get("span").text() === "名称");
    expect(nameField).toBeTruthy();
    const nameInput = nameField!.get("input");
    expect(nameInput.attributes("placeholder")).toBe("Codesome V3");
    await nameInput.setValue("Codesome Lite");
    const key = w.find(".edit-page input[type='password']");
    (key.element as HTMLInputElement).value = "sk-lite-1";
    await key.trigger("input");
    await w.find(".edit-page .head .primary").trigger("click");

    await vi.waitFor(() => expect(ipc.ccSwitchAdd).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchAdd).mock.calls[0]![3];
    expect(arg.mode).toBe("simple");
    expect(arg.name).toBe("Codesome Lite");
    w.unmount();
  });

  it("custom add sends mode=custom with full fields (KI-7①, PP page)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchAdd).mockResolvedValue(RESULT(["mine"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    await w.find("header .primary").trigger("click");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    // Switch the add mode to 自定义.
    await w.findAll("button").find((b) => b.text().includes("自定义"))!.trigger("click");
    const inputs = w.findAll(".edit-page input:not([type='password'])");
    const setVal = async (el: typeof inputs[number], v: string) => {
      (el.element as HTMLInputElement).value = v;
      await el.trigger("input");
    };
    // Custom layout: id, name, baseUrl (claude has no single model field).
    await setVal(inputs[0]!, "mine");
    await setVal(inputs[1]!, "My Provider");
    await setVal(inputs[2]!, "https://example.com/api");
    const key = w.find(".edit-page input[type='password']");
    await setVal(key, "sk-custom-secret-9");
    await w.find(".edit-page .head .primary").trigger("click");

    await vi.waitFor(() => expect(ipc.ccSwitchAdd).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchAdd).mock.calls[0]![3];
    expect(arg.mode).toBe("custom");
    expect(arg.id).toBe("mine");
    expect(arg.name).toBe("My Provider");
    expect(arg.base_url).toBe("https://example.com/api");
    expect(arg.api_key).toBe("sk-custom-secret-9");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(false));
    w.unmount();
  });

  it("renders same-brand instances by their distinct names (R6)", async () => {
    setup();
    const snapshot = RESULT(["codesome-v3", "codesome-v3-lite"]);
    snapshot.providers[0]!.name = "Codesome Main";
    snapshot.providers[1]!.name = "Codesome Lite";
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["Codesome Main", "Codesome Lite"]);
    w.unmount();
  });

  it("renames an instance from the editor and sends the new name (R6)", async () => {
    setup();
    const snapshot = RESULT(["deepseek", "zhipu"]);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const renamed = RESULT(["deepseek", "zhipu"]);
    renamed.providers[0]!.name = "DeepSeek Pro";
    vi.mocked(ipc.ccSwitchEdit).mockResolvedValue(renamed);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    await w.findAll(".card")[0]!.find("button.edit").trigger("click");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    const nameField = w.findAll(".edit-page .field")
      .find((f) => f.find("span").exists() && f.get("span").text() === "名称");
    await nameField!.get("input").setValue("DeepSeek Pro");
    await w.find(".edit-page .head .primary").trigger("click");

    await vi.waitFor(() => expect(ipc.ccSwitchEdit).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchEdit).mock.calls[0]![4];
    expect(arg.patch?.name).toBe("DeepSeek Pro");
    await vi.waitFor(() =>
      expect(w.findAll(".card .name")[0]!.text()).toBe("DeepSeek Pro"));
    w.unmount();
  });

  it("becoming visible again refetches the list (KI-7②)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] }, props: { visible: false } });
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(1));
    // Hidden → visible (user returns from a bash tab where they edited the
    // cc-switch TUI): the kept-alive pane refetches instead of showing stale
    // rows.
    await w.setProps({ visible: true });
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(2));
    w.unmount();
  });

  it("agent toggle refetches with the other agent", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(1));
    await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(2));
    expect(vi.mocked(ipc.ccSwitchProviders).mock.calls[1]![2]).toBe("codex");
    w.unmount();
  });

  it("switching agents drops the stale badge list immediately (PP r5)", async () => {
    setup();
    // Hold the codex fetch pending: during the window the OLD agent's cards
    // (使用中 badge on claude rows) must be GONE — the loading branch covers
    // the gap instead of the old agent's list lingering in the new view.
    let release!: (v: CcSwitchProvidersResult) => void;
    const gate = new Promise<CcSwitchProvidersResult>((r) => (release = r));
    vi.mocked(ipc.ccSwitchProviders)
      .mockResolvedValueOnce(RESULT(["deepseek"]))          // mount (claude)
      .mockImplementationOnce(() => gate);                   // codex, pending
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await nextTick();
    expect(w.findAll(".card").length).toBe(0);          // no stale claude cards
    expect(w.find(".badge").exists()).toBe(false);      // no lingering 使用中
    expect(w.text()).toContain("加载中");
    release(RESULT(["deepseek"]));
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    w.unmount();
  });

  it("a pending switch shows the sticky progress toast, then replaces it in place (手测 r2)", async () => {
    setup();
    let release!: (v: CcSwitchProvidersResult) => void;
    vi.mocked(ipc.ccSwitchSwitch).mockImplementation(
      () => new Promise((res) => (release = res)));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".card")[1]!.find("button.start").trigger("click");
    // DURING the pending op: exactly one sticky progress toast, live.
    const toast = useToastStore();
    await vi.waitFor(() =>
      expect(toast.toasts.filter((x) => x.kind === "progress").length).toBe(1));
    expect(toast.toasts[0]!.message).toContain("切换中");
    // Completing the op replaces it with the success toast in the queue.
    release(RESULT(["deepseek", "zhipu"]));
    await vi.waitFor(() =>
      expect(toast.toasts.map((x) => x.message).join("|")).toContain("已切换到"));
    expect(toast.toasts.some((x) => x.kind === "progress")).toBe(false);
    w.unmount();
  });

  it("the 切换 button on a non-current row activates it (PP r2)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(RESULT(["deepseek", "zhipu"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // Row 1 (zhipu) is not current — its dedicated 切换 button activates.
    await w.findAll(".card")[1]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    expect(vi.mocked(ipc.ccSwitchSwitch).mock.calls[0]![3]).toBe("zhipu");
    // 手测 r2: feedback rides the GLOBAL toast — a sticky progress card
    // (切换中… xS) replaced in place by the ✓ success toast.
    const toast = useToastStore();
    await vi.waitFor(() =>
      expect(toast.toasts.map((x) => x.message).join("|")).toContain("已切换到"));
    expect(toast.toasts[0]!.kind).toBe("success");
    expect(toast.toasts.some((x) => x.kind === "progress")).toBe(false);
    w.unmount();
  });

  it.each([
    ["zh-CN", "当前", "刷新", "切换", "重新应用当前供应商配置", "设为当前供应商"],
    ["en-US", "Current", "Refresh", "Switch", "Reapply the current provider configuration", "Make this provider current"],
  ] as const)("direct labels and switch target agree in %s", async (locale, current, refresh, change, reselect, activate) => {
    const runtime = setup();
    i18n.global.locale.value = locale;
    vi.mocked(ipc.ccSwitchRouting).mockResolvedValue(ROUTING("direct"));
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(RESULT(["zhipu", "deepseek"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(2));
    const [active, other] = w.findAll(".card button.start");
    expect(w.get(".badge.current").text()).toBe(current);
    expect(active!.text()).toBe(refresh);
    expect(active!.attributes("title")).toBe(reselect);
    expect(other!.text()).toBe(change);
    expect(other!.attributes("title")).toBe(activate);
    expect(w.get(".hidden-note").text()).toBe(locale === "zh-CN"
      ? "请求由当前选中的供应商处理。" : "The selected provider handles requests.");
    await other!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith(
      runtime.workspace, runtime.runtimeId, "claude", "zhipu"));
    await vi.waitFor(() => expect(cardNamed(w, "zhipu").get(".start").text()).toBe(refresh));
    w.unmount();
  });

  it("keeps the card action group permanently visible (R10-1)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // 启用/编辑/删除 no longer wait for hover: every card carries the
    // persistent action group whether or not it is the current card.
    for (const card of w.findAll(".card")) {
      const actions = card.find(".actions");
      expect(actions.exists()).toBe(true);
      expect(actions.classes()).toContain("persistent");
      expect(card.find("button.start").exists()).toBe(true);
    }
    w.unmount();
  });

  it("marks the current direct card with a 当前 badge (R10-1)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    const cards = w.findAll(".card");
    expect(cards[0]!.classes()).toContain("current");
    expect(cards[0]!.find(".badge.current").text()).toBe("当前");
    expect(cards[1]!.find(".badge.current").exists()).toBe(false);
    w.unmount();
  });

  it("enabling in direct mode makes exactly one provider current (mutually exclusive, highlighted) (R3)", async () => {
    setup();
    const switched = RESULT(["deepseek", "zhipu"]);
    switched.providers[0]!.is_current = false;
    switched.providers[1]!.is_current = true;
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(switched);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // Before: only deepseek is current.
    expect(w.findAll(".card")[0]!.classes()).toContain("current");
    expect(w.findAll(".card")[1]!.classes()).not.toContain("current");
    // Enable zhipu — direct mode sets it as the unique current provider.
    await w.findAll(".card")[1]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    expect(vi.mocked(ipc.ccSwitchSwitch).mock.calls[0]![3]).toBe("zhipu");
    await vi.waitFor(() => expect(w.findAll(".card")[1]!.classes()).toContain("current"));
    const current = w.findAll(".card.current");
    expect(current).toHaveLength(1);
    expect(current[0]!.get(".name").text()).toBe("zhipu");
    expect(w.findAll(".card")[0]!.classes()).not.toContain("current");
    w.unmount();
  });

  it("renders the official subscription as a normal Provider card (R7)", async () => {
    setup();
    const bare = RESULT(["deepseek", "claude-official"]);
    bare.providers[1]!.base_url = "";
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(bare);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    // Same card shape and same 启用 action as the third-party row — no
    // pinned pseudo-card and no forced 「官方直连」 label.
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    const cards = w.findAll(".card");
    const official = cards[1]!;
    expect(official.get(".name").text()).toBe("claude-official");
    expect(official.get(".url").text()).toBe("");
    expect(official.find("button.start").exists()).toBe(true);
    // cc-switch still hosts these credentials natively → no delete, but the
    // row is editable in place (D-20 subitem 7, like Codex official).
    expect(official.find("button.edit").exists()).toBe(true);
    expect(official.find("button.danger").exists()).toBe(false);
    expect(cards[0]!.find("button.start").exists()).toBe(true);
    expect(cards[0]!.find(".glyph").exists()).toBe(true);
    expect(official.find(".glyph").exists()).toBe(true);
    expect(w.text()).not.toContain("官方直连");
    expect(w.find(".hidden-note").exists()).toBe(true);
    w.unmount();
  });

  it("the official card's 切换 offers cancel-proxy → official direct (PP r3)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    // The leading card is the native official row (bare legacy alias here).
    await w.findAll(".card")[0]!.find("button.start").trigger("click");
    const { confirm } = await import("@tauri-apps/plugin-dialog");
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    // An ordinary switch must never request a login reset.
    expect(vi.mocked(ipc.ccSwitchSwitch).mock.calls[0]![3]).toBe("claude-official");
    const toast = useToastStore();
    await vi.waitFor(() =>
      expect(toast.toasts.map((x) => x.message).join("|"))
        .toContain("default"));
    w.unmount();
  });

  // Exercise the same adapter command and status inspector as the desktop,
  // replacing Tauri transport and cc-switch itself with a temporary fixture.
  for (const agent of ["claude", "codex"] as const) {
    it(agent + " marks only the ambiguous legacy card for key entry", async () => {
      setup();
      const script = resolve(process.cwd(), "../tests/provider_refresh_fixture.py");
      const state = JSON.parse(execFileSync(process.platform === "win32" ? "python" : "python3",
        ["-B", script, agent, "legacy"], { encoding: "utf-8", timeout: 10000 }));
      vi.mocked(ipc.ccSwitchProviders).mockResolvedValue({ agent, providers: state.providers, operation_id: "op" });
      const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
      if (agent === "codex") await w.get('button[aria-label="Codex"]').trigger("click");
      await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
      const marked = w.findAll(".card").filter(c => c.text().includes("补填 API 密钥"));
      expect(marked.map(c => c.get(".name").text())).toEqual(["legacy"]);
      expect(marked[0]!.get("button.start").attributes("disabled")).toBeDefined();
      await marked[0]!.get("button.edit").trigger("click");
      expect(w.find("input[type=password]").exists()).toBe(true);
      expect(w.find(".key-reveal").exists()).toBe(false);
      expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
      w.unmount();
    });

    for (const current of ["default", agent + "-official"]) {
      it.each(["zh-CN", "en-US"] as const)(
        agent + " " + current + " reaches login guidance on first confirmation in %s",
        async (locale) => {
          const pinia = createPinia();
          setActivePinia(pinia);
          const s = setup();
          s.runtimeState = "running";
          i18n.global.locale.value = locale;
          function replay(target?: string): {
            status: Pick<ProviderStatus, "provider_id" | "provider_name" | "auth_status" | "route_mode">;
            providers: CcSwitchProvidersResult["providers"];
            markers: Record<"claude" | "codex", boolean>;
          } {
            const script = resolve(process.cwd(), "../tests/provider_refresh_fixture.py");
            return JSON.parse(execFileSync(process.platform === "win32" ? "python" : "python3",
              ["-B", script, agent, current, ...(target ? [target] : [])],
              { encoding: "utf-8", timeout: 10000 }));
          }
          let state = replay();
          expect(state.status.auth_status).toBe("configured");
          expect(state.markers).toEqual({ claude: true, codex: true });
          const snapshot = () => ({ agent, providers: state.providers, operation_id: "op" });
          vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot());
          vi.mocked(ipc.ccSwitchSwitch).mockImplementationOnce(async (_, __, ___, target) => {
            state = replay(target);
            return snapshot();
          });
          vi.mocked(ipc.getProviderStatus).mockImplementationOnce(async (_, runtime_id) =>
            ({ ...state.status, agent, runtime_id, observed_at: "x" }));
          const w = mount(CcSwitchUiTab, { global: { plugins: [pinia, i18n] } });
          if (agent === "codex") await w.get('button[aria-label="Codex"]').trigger("click");
          await vi.waitFor(() => expect(w.findAll(".card.current button.start")).toHaveLength(1));
          const { confirm } = await import("@tauri-apps/plugin-dialog");
          vi.mocked(ipc.ccSwitchProviders).mockClear();
          await (w.vm as any).refresh();
          expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(1);
          expect(confirm).not.toHaveBeenCalled();
          expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
          const button = w.get(".card.current button.start");
          expect(button.text()).toBe(locale === "zh-CN" ? "刷新" : "Refresh");
          vi.mocked(confirm).mockResolvedValueOnce(false);
          await button.trigger("click");
          await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
          expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
          expect(ipc.getProviderStatus).not.toHaveBeenCalled();
          await button.trigger("click");
          await vi.waitFor(() => expect(s.providerStatuses[agent]?.auth_status).toBe("login_required"));
          expect(confirm).toHaveBeenCalledTimes(2);
          expect(confirm).toHaveBeenCalledWith(expect.stringContaining(agent === "claude" ? "Claude" : "Codex"));
          expect(ipc.ccSwitchSwitch).toHaveBeenCalledExactlyOnceWith(s.workspace, s.runtimeId, agent, "official");
          expect(state.markers).toEqual({ claude: agent !== "claude", codex: agent !== "codex" });
          setTabState(s, "idle", agent);
          const guide = mount(GuidePane, {
            props: { tabId: "tab-1", paneId: "pane-1" }, global: { plugins: [pinia, i18n] },
          });
          expect(guide.get(".banner").text()).toContain(locale === "zh-CN" ? "官方账号登录" : "Official login");
          guide.unmount();
          w.unmount();
        },
      );
    }
  }

  it("refresh on a third-party provider only reloads the list", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    vi.mocked(ipc.ccSwitchProviders).mockClear();
    await (w.vm as any).refresh();
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(1));
    // No destructive clear/login-guide ride-along off the official route.
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it.each([
    ["zh-CN", "当前", "刷新", "点击刷新官方登录信息，可重新登录"],
    ["en-US", "Current", "Refresh", "Click to refresh your official account login and sign in again"],
  ] as const)("keeps the Codex login when confirmation is dismissed in %s", async (locale, badge, refresh, hint) => {
    setup();
    i18n.global.locale.value = locale;
    const { confirm } = await import("@tauri-apps/plugin-dialog");
    vi.mocked(confirm).mockResolvedValueOnce(false);
    const snap = RESULT(["codex-official"]);
    snap.agent = "codex";
    Object.assign(snap.providers[0]!, { app_type: "codex", base_url: "", has_api_key: false });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snap);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.get(".card.current button.start").text()).toBe(refresh));
    expect(w.get(".badge.current").text()).toBe(badge);
    expect(w.get(".card.current button.start").attributes("title")).toBe(hint);
    await w.get(".card.current button.start").trigger("click");
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledWith(expect.stringContaining("Codex")));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.getProviderStatus).not.toHaveBeenCalled();
    w.unmount();
  });

  it("shows one official entry alongside editable legacy configurations without URLs", async () => {
    setup();
    const snapshot = resultWithOfficial();
    // The legacy bare alias is current; the canonical row exists too.
    const legacy = snapshot.providers[0]!;
    legacy.is_current = true;
    snapshot.providers[1]!.is_current = false;
    snapshot.providers.push({ ...legacy, id: "claude-official", name: "Claude Official", is_current: false });
    snapshot.providers.push({ ...legacy, id: "my-relay", name: "My relay", is_current: false });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(4));
    const cards = w.findAll(".card");
    const official = cards.find(card => card.get(".name").text() === "Claude Official")!;
    expect(official).toBeDefined();
    expect(official.classes()).toContain("current");
    // U-28: merged legacy row must use the login refresh IPC on the first confirmation.
    const { confirm } = await import("@tauri-apps/plugin-dialog");
    vi.mocked(confirm).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snapshot);
    await official.get("button.start").trigger("click");
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    await official.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith(
      expect.anything(), expect.anything(), "claude", "official"));
    const custom = cards.find(card => card.get(".name").text() === "My relay");
    expect(custom?.find("button.edit").exists()).toBe(true);
    w.unmount();
  });

  it("keeps a default Codex relay without a display URL alongside the official card", async () => {
    setup();
    const snapshot = RESULT(["default", "codex-official"]);
    snapshot.agent = "codex";
    for (const row of snapshot.providers) {
      Object.assign(row, { app_type: "codex", base_url: "", model: "", has_api_key: false });
    }
    snapshot.providers[0]!.is_current = false;
    snapshot.providers[1]!.is_current = true;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.findAll(".card .name").map(n => n.text())).toEqual(["default", "codex-official"]));
    expect(w.findAll(".card")[1]!.classes()).toContain("current");
    w.unmount();
  });

  it("declining the cancel confirm sends nothing", async () => {
    setup();
    const { confirm } = await import("@tauri-apps/plugin-dialog");
    vi.mocked(confirm).mockResolvedValueOnce(false);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await w.findAll(".card")[0]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it.each([
    ["claude", true], ["claude", false], ["codex", true], ["codex", false],
  ] as const)("confirms and resumes %s in place, toOfficial=%s", async (agent, toOfficial) => {
    const s = setup();
    setTabState(s, "running", agent);
    const tab = s.tabs[0]!;
    const snapshot = resultWithOfficial();
    snapshot.providers[0]!.is_current = !toOfficial;
    snapshot.providers[1]!.is_current = toOfficial;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [{
      session_id: "sess-1", agent, state: "running", conversation_id: "actual", native_idle: true, managed_codex: true,
    }] });
    const { message, confirm } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    if (agent === "codex") await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    const after = structuredClone(snapshot);
    after.providers[0]!.is_current = toOfficial;
    after.providers[1]!.is_current = !toOfficial;
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _a, req: any) => {
      if (req.action !== "switch-check") return { mode: "direct", providers: [] };
      const official = vi.mocked(ipc.ccSwitchSwitch).mock.calls.length ? toOfficial : !toOfficial;
      return { provider_id: official ? agent + "-official" : "deepseek", official, unified: true };
    });
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(after);
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    vi.mocked(ipc.conversationPreflight).mockResolvedValue({ agent, conversation_id: "actual" });
    await w.findAll(".card")[toOfficial ? 0 : 1]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.openSession).toHaveBeenCalledTimes(1));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(ipc.conversationPreflight).toHaveBeenCalledBefore(vi.mocked(confirm));
    expect(ipc.liveSessionConversations).toHaveBeenCalledTimes(2);
    expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1);
    expect(ipc.closeSession).toHaveBeenCalledExactlyOnceWith("sess-1");
    expect(ipc.openSession).toHaveBeenCalledWith(s.runtimeId, expect.any(String), agent,
      s.workspace, expect.anything(), "actual", false);
    expect(message).not.toHaveBeenCalled();
    expect(tab.sessionId).not.toBe("sess-1");
    expect(s.tabs[0]).toBe(tab);
    expect(tab.sessionState).toBe("running");
    w.unmount();
  });

  it.each(["previous", "target", "unknown"])("checks the actual provider after a transport failure (%s)", async actual => {
    const s = setup();
    setTabState(s, "running");
    const snapshot = resultWithOfficial();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [{
      session_id: "sess-1", agent: "claude", state: "running", conversation_id: "one", native_idle: true,
    }] });
    vi.mocked(ipc.conversationPreflight).mockResolvedValue({ agent: "claude", conversation_id: "one" });
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    vi.mocked(ipc.ccSwitchSwitch).mockRejectedValueOnce(new Error("timeout"));
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _a, req: any) => {
      if (req.action !== "switch-check") return { mode: "direct", providers: [] };
      if (!req.target && actual === "unknown") throw new Error("no answer");
      const official = !req.target && actual === "target";
      return { provider_id: official ? "claude-official" : "deepseek", official, unified: false };
    });
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[0]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1);
    if (actual === "unknown") {
      expect(w.text()).toContain("暂停派发");
      expect(w.find(".card.current").exists()).toBe(false);
      s.reopenTab("tab-1");
      expect(ipc.openSession).not.toHaveBeenCalled();
      actual = "previous";
      await w.get(".recheck").trigger("click");
      await vi.waitFor(() => expect(w.text()).not.toContain("暂停派发"));
      s.reopenTab("tab-1");
    }
    expect(ipc.openSession).toHaveBeenCalledTimes(1);
    expect(vi.mocked(ipc.openSession).mock.calls[0]![5]).toBe("one");
    expect(w.get(".card.current .name").text()).toContain(actual === "target" ? "default" : "deepseek");
    w.unmount();
  });

  it.each(["busy", "unknown", "stale", "cancel", "partial"])("protects a split in the background (%s)", async outcome => {
    const s = setup();
    setTabState(s, "running");
    const tab = s.tabs[0]!;
    tab.tree = { kind: "split", axis: "horizontal", ratio: 0.4, first: tab.tree,
      second: { kind: "pane", paneId: "split", sessionType: "claude" } };
    tab.panes.split = { sessionId: "sess-2", sessionState: "running", exit: null };
    s.tabs.push({ ...tab, tabId: "retained", activePaneId: "retained", sessionState: "exited",
      tree: { kind: "pane", paneId: "retained", sessionType: "claude" },
      panes: { retained: { sessionId: "old", sessionState: "exited", exit: { reason: "process_exit", exitCode: 0 } } } });
    s.openCcSwitchUiTab();
    const focus = s.activeTabId;
    const sessions = [1, 2].map(n => ({ agent: "claude", session_id: "sess-" + n,
      state: "running", conversation_id: "c" + n, native_idle: n === 1 || outcome !== "busy" }));
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions });
    vi.mocked(ipc.conversationPreflight).mockImplementation(async (_ws, id) => ({ agent: "claude", conversation_id: id }));
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _a, req: any) => {
      if (req.action !== "switch-check") return { mode: "direct", providers: [] };
      if (outcome === "unknown") throw new Error("providerSwitch unavailable");
      return { provider_id: req.target ? "deepseek" : "claude-official", official: !req.target };
    });
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    const { confirm, message } = await import("@tauri-apps/plugin-dialog");
    if (outcome === "partial") vi.mocked(ipc.openSession).mockImplementationOnce(async () => ({} as any))
      .mockRejectedValueOnce(new Error("resume refused"));
    if (outcome === "cancel") vi.mocked(confirm).mockResolvedValueOnce(false);
    if (outcome === "stale") vi.mocked(confirm).mockImplementationOnce(async () => {
      sessions[1]!.conversation_id = "replacement";
      return true;
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[0]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(outcome === "cancel" ? confirm : message).toHaveBeenCalledTimes(1));
    expect(s.activeTabId).toBe(focus);
    expect(s.tabs[1]!.panes.retained!.sessionState).toBe("exited");
    if (outcome !== "partial") {
      expect(ipc.closeSession).not.toHaveBeenCalled();
      expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    } else {
      expect(tab.panes.split!.sessionState).toBe("failed");
      expect(message).toHaveBeenCalledWith(expect.stringContaining("resume refused"), expect.anything());
      expect(tab.panes["pane-1"]!.sessionState).toBe("running");
      s.setActivePane("tab-1", "split");
      s.reopenTab("tab-1");
      await vi.waitFor(() => expect(tab.panes.split!.sessionState).toBe("running"));
      expect(vi.mocked(ipc.openSession).mock.calls.map(call => call[5])).toEqual(["c1", "c2", "c2"]);
      expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1);
    }
    w.unmount();
  });

  it("leaves every pane and the official route intact for a legacy Codex thread", async () => {
    const store = setup();
    setTabState(store, "running");
    store.tabs[0]!.tree = { kind: "pane", paneId: "pane-1", sessionType: "codex" };
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [{
      session_id: "sess-1", agent: "codex", state: "running", conversation_id: "legacy",
      native_idle: true, managed_codex: false,
    }] });
    const change = vi.fn();
    await expect(store.switchAgentConnection("codex", change)).rejects.toThrow("绑定");
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(change).not.toHaveBeenCalled();
    expect(store.tabs[0]!.sessionState).toBe("running");
  });

  async function legacyPanel() {
    const store = setup();
    setTabState(store, "running", "codex");
    const snapshot = resultWithOfficial();
    snapshot.providers[1]!.is_current = false;
    snapshot.providers[0]!.is_current = true;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({sessions: [{
      agent: "codex", state: "running", session_id: "sess-1", conversation_id: "legacy",
      native_idle: true, managed_codex: false, legacy_openai: true,
    }]});
    vi.mocked(ipc.conversationPreflight).mockResolvedValue({ agent: "codex", conversation_id: "legacy" });
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _a, req: any) => {
      if (req.action !== "switch-check") return { mode: "direct", providers: [] };
      return req.target ? { provider_id: "default", official: true, unified: true }
        : { provider_id: "deepseek", official: false, unified: true };
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[1]!.get("button.start").trigger("click");
    return { w, store };
  }

  it("explains why a legacy Codex thread cannot switch and cancels before reading or transferring history", async () => {
    const { w, store } = await legacyPanel();
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(true));
    expect(w.text()).toContain("绑定");
    expect(w.text()).toContain("deepseek");
    await w.get(".context-picker button:not(.primary)").trigger("click");
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(false));
    expect(ipc.conversationRead).not.toHaveBeenCalled();
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    expect(store.tabs[0]!.sessionState).toBe("running");
    w.unmount();
  });

  it("opens only the confirmed excerpt in the same pane for a legacy Codex conversation", async () => {
    const { w, store } = await legacyPanel();
    const tab = store.tabs[0]!;
    const pane = tab.panes["pane-1"]!;
    Object.assign(pane, { openingPrompt: "private", topicId: "old-topic", workingDirectory: "demo" });
    vi.mocked(ipc.conversationRead).mockResolvedValue({
      schema: "aisc.conversation-read/v1", agent: "codex", conversation_id: "legacy", file_size: 400,
      total: 2, start: 0, malformed_lines: 0, degraded_reason: null,
      messages: [
        { ordinal: 5, role: "user", kind: "message", text: "retain replace" },
        { ordinal: 6, role: "assistant", kind: "message", text: "other" },
      ],
    });
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.createCodexThread).mockResolvedValue({ conversation_id: "fresh" });
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(true));
    await w.get('input[value="messages"]').setValue();
    await vi.waitFor(() => expect(w.findAll(".entry")).toHaveLength(2));
    await w.get(".entry input").setValue(true);
    await w.get(".entry + button").trigger("click");
    expect(w.get<HTMLTextAreaElement>("textarea").element.value).toBe("retain replace");
    await w.get("textarea").setValue("retain final");
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    await w.get(".context-picker .primary").trigger("click");
    await vi.waitFor(() => expect(ipc.openSession).toHaveBeenCalledTimes(1));
    expect(ipc.createCodexThread).toHaveBeenCalledExactlyOnceWith(
      store.workspace, store.runtimeId, "deepseek", "retain final", "demo");
    expect(ipc.openSession).toHaveBeenCalledWith(store.runtimeId, expect.any(String), "codex",
      store.workspace, expect.anything(), "fresh", false, "demo");
    expect(store.tabs[0]).toBe(tab);
    expect(pane.openingPrompt).toBeUndefined();
    expect(pane.topicId).toBeUndefined();
    w.unmount();
  });

  it("does not transfer a legacy Codex excerpt to a replaced destination with the same ID", async () => {
    const { w, store } = await legacyPanel();
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(true));
    await w.get('input[value="excerpt"]').setValue();
    await w.get("textarea").setValue("chosen only for the original destination");
    const changed = resultWithOfficial();
    changed.providers[0]!.is_current = true;
    changed.providers[1]!.is_current = false;
    changed.providers[1]!.base_url = "https://other.example";
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(changed);
    await w.get(".context-picker .primary").trigger("click");
    const { message } = await import("@tauri-apps/plugin-dialog");
    await vi.waitFor(() => expect(message).toHaveBeenCalledWith(expect.stringContaining("连接与列表不一致"), expect.anything()));
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    expect(store.tabs[0]!.sessionId).toBe("sess-1");
    w.unmount();
  });

  it("keeps the native retry target when the route change fails after close", async () => {
    const store = setup();
    setTabState(store, "running");
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [{
      agent: "claude", session_id: "sess-1", conversation_id: "actual", native_idle: true,
    }] });
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    await expect(store.switchAgentConnection("claude", async () => false)).resolves.toBe(false);
    expect(store.tabs[0]!.panes["pane-1"]!).toMatchObject({sessionState: "exited", resumeConversationId: "actual"});
    expect(ipc.openSession).not.toHaveBeenCalled();
  });

  it("allows read-only refresh but blocks official re-login while tabs are open", async () => {
    const s = setup();
    setTabState(s, "running");
    const snap = RESULT(["deepseek", "zhipu"]);
    for (const p of snap.providers) p.is_current = false;
    snap.providers.push({
      id: "claude-official", name: "Claude Official", app_type: "claude",
      base_url: "", model: "", has_api_key: false, api_key_mask: "",
      is_current: true,
    });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snap);
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    vi.mocked(ipc.ccSwitchProviders).mockClear();
    await (w.vm as any).refresh();
    expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(1);
    expect(message).not.toHaveBeenCalled();
    await w.get(".card.current button.start").trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it("hot switches between third parties without reconnecting the active conversation", async () => {
    const s = setup();
    setTabState(s, "running");
    const tab = s.tabs[0]!;
    s.activeTabId = tab.tabId;
    const snapshot = RESULT(["zhipu", "deepseek"]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _a, req: any) =>
      req.action === "switch-check" ? { provider_id: req.target ? "deepseek" : "zhipu", official: false } :
        { mode: "direct", providers: [] });
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snapshot);
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".card")[1]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.openSession).not.toHaveBeenCalled();
    expect(message).not.toHaveBeenCalled();
    expect(s.tabs[0]).toBe(tab);
    expect(tab.sessionState).toBe("running");
    w.unmount();
  });

  it("can pin the already current provider when a failover queue was enabled", async () => {
    const s = setup();
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(RESULT(["deepseek", "zhipu"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(2));
    await w.get(".card.current button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith(s.workspace, s.runtimeId, "claude", "deepseek"));
    w.unmount();
  });

  it("allows an official switch when only another workspace has a tab", async () => {
    const direct = ROUTING("direct");
    vi.mocked(ipc.ccSwitchRouting).mockResolvedValue({
      ...direct, providers: [{ ...direct.providers[0], id: "default", name: "default",
        current: false, enabled: false, official: true }, ...direct.providers],
    });
    const ws = useWorkspacesStore();
    const s = setup();
    await ws.launcher.initTabs([]);
    setTabState(s, "running", "codex");
    const other = ws.activeRuntime;
    ws.openLauncher();
    s.workspace = "C:/second";
    s.runtimeId = "second-runtime";
    await ws.launcher.initTabs([]);
    expect(s.tabs).toHaveLength(0);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[0]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith("C:/second", "second-runtime", "claude", "claude-official"));
    expect(other.tabs.value[0]?.sessionState).toBe("running");
    expect(ipc.closeSession).not.toHaveBeenCalled();
    w.unmount();
  });

  it("rechecks when a tab opens during the cancel-proxy confirmation", async () => {
    const s = setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    const { confirm, message } = await import("@tauri-apps/plugin-dialog");
    vi.mocked(confirm).mockImplementationOnce(async () => {
      setTabState(s, "running", "claude");
      return true;
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[0]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledWith(
      expect.stringContaining("完成当前轮次"), expect.anything()));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(s.tabs).toHaveLength(1);
    w.unmount();
  });

  it("list order is pinned to first-seen (the edit dance never reshuffles)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, {
      global: { plugins: [i18n] }, props: { visible: false },
    });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // A later snapshot arrives reversed (what a server-side delete→re-add
    // used to do to the order) — the display keeps first-seen order.
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["zhipu", "deepseek"]));
    await w.setProps({ visible: true });
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(2));
    const names = w.findAll(".card .name").map((n) => n.text());
    expect(names[0]!.startsWith("deepseek")).toBe(true);
    expect(names[1]!.startsWith("zhipu")).toBe(true);
    w.unmount();
  });

  it("delete asks for confirmation and posts the op", async () => {
    setup();
    const { confirm } = await import("@tauri-apps/plugin-dialog");
    vi.mocked(ipc.ccSwitchDelete).mockResolvedValue(RESULT(["zhipu"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".card")[0]!.find(".danger").trigger("click");
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(ipc.ccSwitchDelete).toHaveBeenCalledTimes(1));
    expect(vi.mocked(ipc.ccSwitchDelete).mock.calls[0]![3]).toBe("deepseek");
    w.unmount();
  });

  it("surfaces adapter errors without losing the list", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders)
      .mockResolvedValueOnce(RESULT(["deepseek"]))
      .mockRejectedValueOnce(new Error("AISC_ERR_CC_SWITCH_PROVIDER_NO_SWITCH_TARGET"));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await vi.waitFor(() => expect(w.find(".banner.err").exists()).toBe(true));
    await w.findAll(".agent-toggle button")[0]!.trigger("click");
    // Switching back refetches (default mock: 2 rows) and clears the error.
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await vi.waitFor(() => expect(w.find(".banner.err").exists()).toBe(false));
    w.unmount();
  });

  // --- IDEA-5 (5d): mapping slots + dropdown tiers + switch feedback ---

  function resultWithRoles(): CcSwitchProvidersResult {
    const r = RESULT(["deepseek"]);
    r.providers[0] = {
      ...r.providers[0]!,
      role_env: {
        ANTHROPIC_MODEL: "deepseek-v4-pro[1m]",
        ANTHROPIC_DEFAULT_OPUS_MODEL: "deepseek-v4-pro[1m]",
        ANTHROPIC_DEFAULT_SONNET_MODEL: "deepseek-v4-pro[1m]",
        ANTHROPIC_DEFAULT_HAIKU_MODEL: "deepseek-v4-flash",
        CLAUDE_CODE_SUBAGENT_MODEL: "deepseek-v4-flash",
      },
      known_models: ["deepseek-chat", "deepseek-v4-pro", "deepseek-v4-pro[1m]",
                     "deepseek-v4-flash"],
    };
    return r;
  }

  it("claude edit writes all five role slots explicitly (PP page)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithRoles());
    vi.mocked(ipc.ccSwitchEdit).mockResolvedValue(resultWithRoles());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".card")[0]!.find("button.edit").trigger("click"); // 编辑
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));

    // Advanced tier to reach the mapping editor.
    await w.findAll(".tiers button").find((b) => b.text().includes("高级模式"))!.trigger("click");
    // Three main role rows; expand the advanced pair.
    await vi.waitFor(() => expect(w.findAll(".mapping input[list]").length).toBe(3));
    await w.findAll(".mapping .link")[0]!.trigger("click"); // 展开高级槽位
    const slots = w.findAll(".mapping input[list]");
    expect(slots.length).toBe(5);
    // Fixture order after expansion: main trio (sonnet/opus/haiku) then
    // MODEL + SUBAGENT in the advanced block.
    const setVal = async (el: typeof slots[number], v: string) => {
      (el.element as HTMLInputElement).value = v;
      await el.trigger("input");
    };
    // HAIKU is main row 3 (index 2); MODEL is advanced (index 3); SUBAGENT last.
    await setVal(slots[2]!, "deepseek-v4-flash[1m]");
    await setVal(slots[4]!, ""); // SUBAGENT → null delete
    // [1m] toggles exist on MODEL/OPUS/SONNET only.
    const oneMBtns = w.findAll("button.one-m");
    expect(oneMBtns.length).toBe(3); // opus + sonnet (main) + model (expanded)
    expect(oneMBtns[0]!.classes()).toContain("on"); // fixture prefilled [1m]
    await oneMBtns[0]!.trigger("click"); // strip from OPUS row
    const opusVal = (w.findAll(".mapping input[list]")[0]!.element as HTMLInputElement).value;
    expect(opusVal.endsWith("[1m]")).toBe(false);
    await oneMBtns[0]!.trigger("click"); // re-append
    await w.find(".edit-page .head .primary").trigger("click");

    await vi.waitFor(() => expect(ipc.ccSwitchEdit).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchEdit).mock.calls[0]![4];
    expect(arg.patch?.env).toEqual({
      ANTHROPIC_MODEL: "deepseek-v4-pro[1m]",
      ANTHROPIC_DEFAULT_OPUS_MODEL: "deepseek-v4-pro[1m]",
      ANTHROPIC_DEFAULT_SONNET_MODEL: "deepseek-v4-pro[1m]",
      ANTHROPIC_DEFAULT_HAIKU_MODEL: "deepseek-v4-flash[1m]",
      CLAUDE_CODE_SUBAGENT_MODEL: null,
    });
    expect(arg.patch?.model).toBeUndefined();
    w.unmount();
  });

  it("codex edit keeps the single model field (PP page)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchEdit).mockResolvedValue(RESULT(["deepseek"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".agent-toggle button")[1]!.trigger("click"); // codex
    await vi.waitFor(() => expect(ipc.ccSwitchProviders).toHaveBeenCalledTimes(2));
    await w.findAll(".card")[0]!.find("button.edit").trigger("click");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    expect(w.find(".mapping input[list]").exists()).toBe(false); // no role rows on simple tier
    await w.find(".edit-page .head .primary").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchEdit).toHaveBeenCalledTimes(1));
    const arg = vi.mocked(ipc.ccSwitchEdit).mock.calls[0]![4];
    expect(arg.patch?.env).toBeUndefined();
    expect(arg.patch?.model).toBe("m"); // fixture model
    w.unmount();
  });

  it("the mapping dropdown merges fetched ∪ known (PP page)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithRoles());
    vi.mocked(ipc.ccSwitchFetchModels).mockResolvedValue({
      available: true, models: ["remote-model-x"], message: "",
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".card")[0]!.find("button.edit").trigger("click");
    await w.findAll(".tiers button").find((b) => b.text().includes("高级模式"))!.trigger("click");
    await vi.waitFor(() => expect(w.findAll(".mapping input[list]").length).toBe(3));

    const opts = () =>
      w.findAll("#pp-map-candidates option").map((o) => o.attributes("value"));
    expect(opts()).toContain("deepseek-chat");
    expect(opts()).toContain("deepseek-v4-flash");

    await w.findAll("button").find((b) => b.text().includes("拉取模型列表"))!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchFetchModels).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => {
      expect(opts()).toContain("remote-model-x");
      expect(opts()).toContain("deepseek-chat");
    });
    w.unmount();
  });

  it("an unavailable fetch shows the hint, never an error banner (PP page)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithRoles());
    vi.mocked(ipc.ccSwitchFetchModels).mockResolvedValue({
      available: false, models: [], message: "HTTP 401 Unauthorized",
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".card")[0]!.find("button.edit").trigger("click");
    await w.findAll(".tiers button").find((b) => b.text().includes("高级模式"))!.trigger("click");
    await w.findAll("button").find((b) => b.text().includes("拉取模型列表"))!.trigger("click");
    await vi.waitFor(() => expect(w.find(".hint.warn").exists()).toBe(true));
    expect(w.find(".hint.warn").text()).toContain("401");
    expect(w.find(".banner.err").exists()).toBe(false);
    w.unmount();
  });

  it("edit page keeps simple fields and appends the advanced groups on the advanced tier", async () => {
    setup();
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithRoles());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(1));
    await w.findAll(".card")[0]!.find("button.edit").trigger("click");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));

    // Simple tier: connection fields only — no upstream format, compact
    // watermark or mapping section.
    const hasField = (label: string) => w.findAll(".edit-page .field")
      .some((f) => f.find("span").exists() && f.get("span").text() === label);
    expect(hasField("名称")).toBe(true);
    expect(w.find(".mapping").exists()).toBe(false);
    expect(w.find('input[inputmode="numeric"]').exists()).toBe(false);

    // Advanced = simple + the three appended groups.
    await w.findAll(".tiers button").find((b) => b.text().includes("高级模式"))!.trigger("click");
    await vi.waitFor(() => expect(w.find(".mapping").exists()).toBe(true));
    expect(hasField("名称")).toBe(true); // simple fields stay visible
    expect(hasField("上游格式")).toBe(true);
    expect(hasField("压缩阈值")).toBe(true);
    expect(w.find('input[inputmode="numeric"]').exists()).toBe(true);
    w.unmount();
  });

  it("official codex edit has no simple/advanced tiers (model + compact + mapping only)", async () => {
    setup();
    const snapshot = RESULT(["codex-official"]);
    snapshot.agent = "codex";
    Object.assign(snapshot.providers[0]!, {
      name: "Codex Official", app_type: "codex", base_url: "", has_api_key: false,
    });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.get(".card .name").text()).toBe("Codex Official"));
    await w.get(".card button[title='编辑']").trigger("click");
    await vi.waitFor(() => expect(w.find(".edit-page").exists()).toBe(true));
    // The official special case skips the tier control and renders the
    // model + compact + mapping groups directly.
    expect(w.find(".edit-page .tiers").exists()).toBe(false);
    expect(w.find(".mapping").exists()).toBe(true);
    expect(w.find('input[inputmode="numeric"]').exists()).toBe(true);
    expect(w.find('input[type="password"]').exists()).toBe(false);
    w.unmount();
  });

  it("the newly-current row flashes after a switch", async () => {
    setup();
    const switched = RESULT(["zhipu", "deepseek"]); // zhipu now current
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(switched);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".card")[1]!.find("button.start").trigger("click"); // activate deepseek→target id
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    // flashId targets the row id ("deepseek"), present until the 1.3s timer.
    await vi.waitFor(() =>
      expect(w.findAll(".card").some((r) => r.classes().includes("flash"))).toBe(true));
    w.unmount();
  });
});

/** R4: the per-engine r4 fixture — the settings snapshot the routing IPC
 * returns for one agent. `mode` is the persisted global single-select that
 * the segmented control must surface and switch. */
function ROUTING(mode: "direct" | "routing") {
  return {
    mode,
    active: true,
    providers: [{
      id: "deepseek", name: "deepseek", models: ["m1"], current: true,
      enabled: true, official: false, queue_enabled: true, policy: "inherit" as const,
    }],
  };
}

describe("CcSwitchUiTab routing mode segmented control (R4)", () => {
  it("shows the two modes as an always-visible segmented control and switches mode", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, _agent, request) =>
        ROUTING((request as { mode?: "direct" | "routing" }).mode ?? "direct"),
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[0]?.attributes("aria-checked")).toBe("true"));

    // The control is lifted OUT of the <details> fold — always visible.
    expect(w.find("details .mode-switch").exists()).toBe(false);
    const segs = w.findAll(".mode-switch button");
    expect(segs.map((b) => b.text())).toEqual(["直连", "路由"]);
    // R10-1: shadcn-style segmented control — each segment names its mode.
    expect(segs.map((b) => b.attributes("data-mode")))
      .toEqual(["direct", "routing"]);
    expect(segs[0]!.classes()).toContain("active");
    expect(segs[0]!.attributes("aria-checked")).toBe("true");
    expect(segs[1]!.attributes("aria-checked")).toBe("false");

    await segs[1]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "mode", mode: "routing" },
    ));
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    w.unmount();
  });

  it("warns about unsynced settings after reopening and keeps direct recovery available", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, _agent, request) => (request as { mode?: string }).mode === "direct"
        ? ROUTING("direct") : { ...ROUTING("routing"), sync_pending: true },
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.text()).toContain("路由队列尚未同步"));
    expect(w.text()).not.toContain("当前使用路由。");
    await w.get('[data-mode="direct"]').trigger("click");
    await vi.waitFor(() => expect(w.get('[data-mode="direct"]').attributes("aria-checked")).toBe("true"));
    expect(w.text()).not.toContain("路由队列尚未同步");
    w.unmount();
  });

  it("recovers transient failures without resetting the timer on reload or retrying after success", async () => {
    setup();
    const calls = vi.mocked(ipc.ccSwitchRouting);
    calls.mockImplementation(async (_ws, _rt, _agent, request) =>
      (request as { action: string }).action === "auto_retry" ? ROUTING("routing") : {
        ...ROUTING("routing"), sync_pending: true, sync_state: "failed", retries_left: 3,
      });
    vi.useFakeTimers();
    try {
      const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
      await vi.advanceTimersByTimeAsync(0);
      expect(w.find('[role="alert"]').exists()).toBe(true);
      await vi.advanceTimersByTimeAsync(30000);
      expect(calls.mock.calls.filter(call => (call[3] as { action: string }).action === "auto_retry")).toHaveLength(1);
      expect(w.find('[role="alert"]').exists()).toBe(false);
      w.unmount();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows only safe diagnostics and retries the saved route", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(async (_ws, _rt, _agent, request) => {
      const action = (request as { action: string }).action;
      if (action === "mode") throw { technical_detail: "Bearer secret-fixture" };
      return action === "retry" ? ROUTING("routing") : {
        ...ROUTING("routing"), sync_pending: true, sync_state: "rolled_back",
        sync_detail: "cc-switch: claude port 15701 occupied", retries_left: 0,
      };
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.text()).toContain("已恢复旧配置"));
    await w.get('[data-mode="direct"]').trigger("click");
    await nextTick();
    expect(w.text()).not.toContain("secret-fixture");
    expect(w.get('[role="alert"]').text()).toContain("Claude");
    expect(w.get('[role="alert"] details').text()).toContain("15701 occupied");
    await vi.waitFor(() => expect(w.get('[role="alert"] button').attributes("disabled")).toBeUndefined());
    await w.get('[role="alert"] button').trigger("click");
    await vi.waitFor(() => expect(w.find('[role="alert"]').exists()).toBe(false));
    w.unmount();
  });

  it("reloads unsynced intent when a queue write fails", async () => {
    setup();
    let failed = false;
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, _agent, request) => {
        if ((request as { mode?: string }).mode === "routing") {
          failed = true;
          throw new Error("queue failure");
        }
        return failed ? { ...ROUTING("routing"), sync_pending: true } : ROUTING("direct");
      },
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.get('[data-mode="direct"]').attributes("aria-checked")).toBe("true"));
    await w.get('[data-mode="routing"]').trigger("click");
    await vi.waitFor(() => expect(w.text()).toContain("路由队列尚未同步"));
    expect(w.get('[data-mode="routing"]').attributes("aria-checked")).toBe("true");
    w.unmount();
  });

  it("only suggests a manual model list refresh in Codex routing", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockResolvedValue(ROUTING("routing"));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.get('[data-mode="routing"]').attributes("aria-checked")).toBe("true"));
    expect(w.text()).not.toContain("手动重启 Codex");
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.text()).toContain("手动重启 Codex"));
    w.unmount();
  });

  it("keeps an independent global selection per engine (Claude / Codex)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, agent, request) => {
        const r = request as { action?: string; mode?: "direct" | "routing" };
        if (r.action === "mode") return ROUTING(r.mode!);
        return ROUTING(agent === "codex" ? "routing" : "direct");
      },
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[0]!.attributes("aria-checked")).toBe("true"));

    // Codex was persisted in routing mode independently of Claude.
    await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "codex", { has_open_tabs: false, action: "get" },
    ));
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));

    // Switching Codex to direct must be addressed to the codex engine only.
    await w.findAll(".mode-switch button")[0]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "codex",
      { has_open_tabs: false, action: "mode", mode: "direct" },
    ));
    w.unmount();
  });
});

/** R5: a stateful routing IPC fake so per-mode candidate pools, multi-select
 * and the global fallback order are observable through the real component. */
function routingHarness(
  initialMode: "direct" | "routing",
  providers: { id: string; name: string; models: string[]; current?: boolean;
    routing?: boolean; official?: boolean }[],
) {
  let mode = initialMode;
  const pools = providers.map((p) => ({ ...p }));
  const enabled = (p: typeof pools[number]) => mode === "direct"
    ? Boolean(p.current)
    : Boolean(p.routing ?? p.current);
  const snapshot = () => ({
    mode, active: true,
    providers: pools.map((p) => ({
      id: p.id, name: p.name, models: p.models, current: Boolean(p.current),
      enabled: enabled(p), official: Boolean(p.official), queue_enabled: false,
      policy: (enabled(p) ? "enabled" : "disabled") as "enabled" | "disabled",
    })),
  });
  const fn = vi.fn(async (_ws: string, _rt: string, _agent: string, request: unknown) => {
    const r = request as { action?: string; mode?: typeof mode;
      provider?: string; policy?: string; order?: string[] };
    if (r.action === "mode") mode = r.mode!;
    if (r.action === "eligibility") {
      const target = pools.find((p) => p.id === r.provider)!;
      if (r.mode === "routing") target.routing = r.policy === "enabled";
    }
    if (r.action === "reorder" && r.order) {
      // Mirror the backend `_ordered_items` seam: listed ids in that order,
      // then any id missing from the list appended in catalog order (a bare
      // `indexOf` would sort unlisted providers to the front at -1).
      const rank = new Map(r.order.map((id, i) => [id, i]));
      const tail = r.order.length;
      pools.sort((a, b) => (rank.get(a.id) ?? tail) - (rank.get(b.id) ?? tail));
    }
    return snapshot();
  });
  return { fn };
}

const cardNamed = (w: ReturnType<typeof mount>, name: string) =>
  w.findAll(".card").find((c) => c.get(".name").text() === name)!;

describe("CcSwitchUiTab routing candidate pool (R5)", () => {
  it.each([
    ["zh-CN", "routing", "路由", "启用", "停用", "自动回退"],
    ["en-US", "routing", "Routing", "Enable", "Disable", "automatically falls back"],
  ] as const)("%s %s labels follow the eligibility IPC", async (locale, mode, name, enable, disable, fallback) => {
    const runtime = setup();
    i18n.global.locale.value = locale;
    const h = routingHarness(mode, [
      { id: "a", name: "Alpha", models: ["m1"] },
      { id: "b", name: "Beta", models: ["m1"], [mode]: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    const button = () => cardNamed(w, "a").get(".start");
    await vi.waitFor(() => expect(button().text()).toBe(enable));
    if (mode === "routing" && locale === "zh-CN")
      expect(w.get(".hidden-note").text()).toBe("按优先级选择已启用的供应商，故障时自动回退。");
    expect(w.get(".hidden-note").text()).toContain(fallback);
    expect(w.find(".actual").exists()).toBe(false);
    for (const [label, policy, next] of [[enable, "enabled", disable], [disable, "disabled", enable]] as const) {
      expect(button().attributes("title")).toContain(label);
      expect(button().attributes("title")).toContain(name);
      await button().trigger("click");
      await vi.waitFor(() => expect(h.fn).toHaveBeenCalledWith(runtime.workspace, runtime.runtimeId, "claude",
        { has_open_tabs: false, action: "eligibility", mode, provider: "a", policy }));
      await vi.waitFor(() => expect(button().text()).toBe(next));
    }
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it("toggles multiple providers into the routing pool via their cards (R5/R10-2)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "a", name: "Alpha", models: ["m1"] },
      { id: "b", name: "Beta", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));

    await cardNamed(w, "a").find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "eligibility", mode: "routing", provider: "a", policy: "enabled" },
    ));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(true));

    await cardNamed(w, "b").find("button.start").trigger("click");
    await vi.waitFor(() => expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(true));

    // Stopping one provider must not clear the other's pool membership.
    await cardNamed(w, "a").find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "eligibility", mode: "routing", provider: "a", policy: "disabled" },
    ));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(false));
    expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(true);
    w.unmount();
  });

  it("keeps the official subscription out of the routing pool (D-20 subitem 6)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "claude-official", name: "Claude Official", models: ["m1"], official: true },
      { id: "third", name: "Third", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["claude-official", "third"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    // The official subscription is direct-only: no 启用 action in routing.
    const official = cardNamed(w, "claude-official");
    expect(official.find(".badge.enabled").exists()).toBe(false);
    expect(official.find("button.start").attributes("disabled")).toBeDefined();

    expect(w.text()).toContain("请手动启用");
    // Third-party candidates still toggle normally.
    await cardNamed(w, "third").find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "eligibility", mode: "routing", provider: "third", policy: "enabled" },
    ));
    await vi.waitFor(() => expect(
      cardNamed(w, "third").find(".badge.enabled").exists()).toBe(true));
    expect(w.text()).not.toContain("请手动启用");
    w.unmount();
  });
});

describe("CcSwitchUiTab card enable follows the active mode (review 误1)", () => {
  it("card 启用 toggles the routing candidate pool instead of current (误1)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "beta", name: "Beta", models: ["m1"], routing: true },
      { id: "alpha", name: "Alpha", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["beta", "alpha"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    const alpha = () => cardNamed(w, "alpha");

    // Routing mode: enabling Alpha writes its routing pool membership.
    await alpha().find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "eligibility", mode: "routing", provider: "alpha", policy: "enabled" },
    ));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(alpha().find(".badge.enabled").exists()).toBe(true));

    w.unmount();
  });

  it("removes the per-model routing editor and routing candidate pool (R10-2)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    expect(w.find("details.routing").exists()).toBe(false);
    expect(w.find("select.preferred").exists()).toBe(false);
    expect(w.find("button.save-routing").exists()).toBe(false);
    expect(w.find(".candidates").exists()).toBe(false);
    w.unmount();
  });
});

describe("CcSwitchUiTab D-20 switch guards", () => {
  it.each([
    ["direct", "routing"], ["routing", "direct"],
  ] as const)("blocks %s → %s until the exited Bash tab is closed", async (from, to) => {
    const s = setup();
    setTabState(s, "exited", "bash");
    const h = routingHarness(from, [{ id: "a", name: "Alpha", models: ["m1"] }]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    const mode = (name: string) => w.get(`button[data-mode="${name}"]`);
    await vi.waitFor(() => expect(mode(from).attributes("aria-checked")).toBe("true"));
    h.fn.mockClear();
    await mode(to).trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledWith(
      expect.stringContaining("关闭当前工作区的全部会话标签"), expect.anything()));
    expect(mode(from).attributes("aria-checked")).toBe("true");
    expect(h.fn).not.toHaveBeenCalled();
    expect(s.tabs).toHaveLength(1);
    expect(ipc.closeSession).not.toHaveBeenCalled();

    s.tabs = [];
    await mode(to).trigger("click");
    await vi.waitFor(() => expect(mode(to).attributes("aria-checked")).toBe("true"));
    expect(h.fn).toHaveBeenCalledWith(s.workspace, s.runtimeId, "claude", { has_open_tabs: false, action: "mode", mode: to });
    w.unmount();
  });

  it.each([
    ["routing", false], ["routing", true],
  ] as const)("allows %s changes except disabling the last candidate with a split tab, enabled=%s", async (mode, enabled) => {
    const s = setup();
    setTabState(s, "running", "codex");
    const tab = s.tabs[0]!;
    tab.tree = { kind: "split", axis: "horizontal", ratio: 0.5, first: tab.tree,
      second: { kind: "pane", paneId: "bash", sessionType: "bash" } };
    tab.panes.bash = { sessionId: "shell", sessionState: "running", exit: null };
    s.openCcSwitchUiTab();
    const h = routingHarness(mode, [
      { id: "a", name: "Alpha", models: ["m1"], [mode]: enabled },
      { id: "b", name: "Beta", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    const button = () => cardNamed(w, "a").get("button.start");
    if (enabled) {
      await cardNamed(w, "b").get("button.start").trigger("click");
      await vi.waitFor(() => expect(cardNamed(w, "b").classes()).toContain("enabled"));
    }
    await button().trigger("click");
    await vi.waitFor(() => expect(cardNamed(w, "a").classes().includes("enabled")).toBe(!enabled));
    expect(message).not.toHaveBeenCalled();
    const last = enabled ? "b" : "a";
    const lastButton = () => cardNamed(w, last).get("button.start");
    const label = lastButton().text();
    h.fn.mockClear();
    await lastButton().trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledWith(
      expect.stringContaining("最后一家"), expect.anything()));
    expect(h.fn).not.toHaveBeenCalled();
    expect(lastButton().text()).toBe(label);
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(s.tabs[0]?.tree.kind).toBe("split");
    s.tabs = [];
    await lastButton().trigger("click");
    await vi.waitFor(() => expect(h.fn).toHaveBeenCalledWith(s.workspace, s.runtimeId, "claude",
      { has_open_tabs: false, action: "eligibility", mode, provider: last, policy: "disabled" }));
    w.unmount();
  });

  it("disables the official card's 启用 in routing (subitem 6)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "claude-official", name: "Claude Official", models: ["m1"] },
      { id: "third", name: "Third", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["claude-official", "third"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    const official = cardNamed(w, "claude-official").find("button.start");
    expect(official.attributes("disabled")).toBeDefined();
    expect(official.attributes("title")).toBe("官方订阅仅支持直连");
    expect(cardNamed(w, "third").find("button.start").attributes("disabled"))
      .toBeUndefined();
    w.unmount();
  });
});

describe("CcSwitchUiTab list-view highlight (R10-1)", () => {
  it("recognizes a last-provider rejection by code after the panel snapshot changes", async () => {
    const s = setup();
    s.openCcSwitchUiTab();
    const h = routingHarness("routing", [
      { id: "a", name: "Alpha", models: ["m1"], routing: true },
      { id: "b", name: "Beta", models: ["m1"], routing: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".rank")).toHaveLength(2));
    vi.mocked(ipc.ccSwitchRouting).mockRejectedValueOnce({ code: "AISC_ERR_CC_SWITCH_LAST_PROVIDER" });
    await cardNamed(w, "a").get("button.start").trigger("click");
    await vi.waitFor(() => expect(w.get('[role="alert"]').text()).toContain("最后一家"));
    w.unmount();
  });

  it("excludes official cards from routing priority and moves past them", async () => {
    const runtime = setup();
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
      { id: "claude-official", name: "Claude", models: [], official: true },
      { id: "beta", name: "Beta", models: ["m1"], routing: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["alpha", "claude-official", "beta"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(cardNamed(w, "beta").get(".rank").text()).toBe("2"));
    const official = cardNamed(w, "claude-official");
    expect(official.find(".handle-group").exists()).toBe(false);
    expect(official.find(".rank").exists()).toBe(false);
    expect(official.get(".start").attributes("disabled")).toBeDefined();
    await cardNamed(w, "alpha").get(".move.down").trigger("click");
    await vi.waitFor(() => expect(h.fn).toHaveBeenCalledWith(runtime.workspace, runtime.runtimeId, "claude",
      { has_open_tabs: false, action: "reorder", order: ["beta", "alpha"] }));
    w.unmount();
  });

  it("marks enabled cards with 已启用 plus their fallback rank in routing mode", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
      { id: "beta", name: "Beta", models: ["m1"] },
      { id: "gamma", name: "Gamma", models: ["m1"], routing: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["alpha", "beta", "gamma"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    const card = (name: string) => cardNamed(w, name);

    // Routing mode highlights candidate-pool membership, not cc-switch current.
    await vi.waitFor(() => expect(card("alpha").find(".rank").exists()).toBe(true));
    expect(card("alpha").classes()).toContain("enabled");
    expect(card("alpha").find(".badge.enabled").text()).toBe("已启用");
    expect(card("gamma").find(".badge.enabled").text()).toBe("已启用");
    // The order number follows the card order = fallback priority.
    expect(card("alpha").find(".rank").text()).toBe("1");
    expect(card("gamma").find(".rank").text()).toBe("2");

    // A card outside the pool is dimmed and carries no 已启用 badge.
    expect(card("beta").classes()).toContain("dim");
    expect(card("beta").find(".rank").exists()).toBe(false);
    expect(card("beta").find(".badge.enabled").exists()).toBe(false);
    w.unmount();
  });

  it("renders cards in the routing snapshot order, not the store's first-seen order (R10-2)", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
      { id: "beta", name: "Beta", models: ["m1"] },
      { id: "gamma", name: "Gamma", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    // The store sees a different first-seen order; the snapshot wins.
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["gamma", "alpha", "beta"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["alpha", "beta", "gamma"]);
    w.unmount();
  });
});

describe("CcSwitchUiTab drag reorder (R10-2)", () => {
  it("dragging a card onto another persists the new global fallback order with tabs open", async () => {
    setTabState(setup(), "running");
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
      { id: "beta", name: "Beta", models: ["m1"], routing: true },
      { id: "gamma", name: "Gamma", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["alpha", "beta", "gamma"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await vi.waitFor(() => expect(
      cardNamed(w, "alpha").find(".drag-handle").exists()).toBe(true));

    // Drag Alpha (first) onto Gamma (last): it lands after Gamma.
    await cardNamed(w, "alpha").find(".drag-handle").trigger("dragstart");
    await cardNamed(w, "gamma").trigger("dragover");
    await cardNamed(w, "gamma").trigger("drop");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: true, action: "reorder", order: ["beta", "gamma", "alpha"] },
    ));
    await vi.waitFor(() => expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["beta", "gamma", "alpha"]));

    // Reopening the tab fetches the persisted order from the snapshot.
    w.unmount();
    const w2 = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w2.findAll(".card .name").map((n) => n.text()))
      .toEqual(["beta", "gamma", "alpha"]));
    w2.unmount();
  });

  it("moves a card with the accessible control and persists the order", async () => {
    setup();
    const h = routingHarness("routing", [
      { id: "alpha", name: "Alpha", models: ["m1"], routing: true },
      { id: "beta", name: "Beta", models: ["m1"], routing: true },
      { id: "gamma", name: "Gamma", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["alpha", "beta", "gamma"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await vi.waitFor(() => expect(
      cardNamed(w, "gamma").find(".move.up").exists()).toBe(true));

    await cardNamed(w, "gamma").find(".move.up").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { has_open_tabs: false, action: "reorder", order: ["alpha", "gamma", "beta"] },
    ));
    await vi.waitFor(() => expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["alpha", "gamma", "beta"]));
    w.unmount();
  });
});

describe("native migration waiting for session tabs", () => {
  const waiting = { ...ROUTING("routing"), sync_pending: true, sync_state: "waiting_tabs" };

  it("resumes a patrol wait once on first read of an already empty matching workspace", async () => {
    const s = setup();
    const ui = useCcSwitchUiStore();
    const calls = vi.mocked(ipc.ccSwitchRouting).mockResolvedValue(waiting);
    for (const [ws, rt] of [["other", s.runtimeId], [s.workspace, "other"]] as const) {
      await ui.routing(ws, rt, "claude", { action: "get" });
    }
    await nextTick();
    expect(calls).toHaveBeenCalledTimes(2);
    calls.mockClear();
    for (let i = 0; i < 3; i++) {
      await ui.routing(s.workspace, s.runtimeId, "claude", { action: "get" });
      await nextTick();
    }
    expect(calls).toHaveBeenNthCalledWith(2, s.workspace, s.runtimeId, "claude",
      { action: "resume", has_open_tabs: false });
    expect(calls.mock.calls.filter(call => (call[3] as { action: string }).action === "resume")).toHaveLength(1);
  });

  it("ignores a late waiting snapshot when a concurrent manual retry already succeeded", async () => {
    const s = setup();
    const ui = useCcSwitchUiStore();
    let finish!: () => void;
    const held = new Promise<void>(resolve => { finish = resolve; });
    const calls = vi.mocked(ipc.ccSwitchRouting)
      .mockImplementationOnce(async () => { await held; return waiting; })
      .mockResolvedValue(ROUTING("routing"));
    const reading = ui.routing(s.workspace, s.runtimeId, "claude", { action: "get" });
    const result = await ui.routing(s.workspace, s.runtimeId, "claude", { action: "retry" });
    finish();
    expect(await reading).toEqual(result);
    await nextTick();
    expect(calls).toHaveBeenCalledTimes(2);
  });

  it("resumes once after the last retained tab closes, even after closing the panel", async () => {
    const s = setup();
    setTabState(s, "exited", "bash");
    vi.mocked(ipc.closeSession).mockResolvedValue({ reason: "user_close", exit_code: null, finished_at_ms: 1 });
    const retained = s.tabs[0]!;
    setTabState(s, "running", "codex");
    s.tabs.push({ ...retained, tabId: "retained" });
    const calls = vi.mocked(ipc.ccSwitchRouting);
    calls.mockImplementation(async (_ws, _rt, _agent, request) =>
      (request as { action: string }).action === "resume" ? ROUTING("routing")
        : { ...ROUTING("routing"), sync_pending: true, sync_state: "waiting_tabs" });
    const panel = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(panel.get('[data-mode="routing"]').attributes("aria-checked")).toBe("true"));
    expect(calls).toHaveBeenCalledWith(s.workspace, s.runtimeId, "claude", { action: "get", has_open_tabs: true });
    panel.unmount();
    calls.mockClear();
    await s.removeTab("tab-1");
    expect(calls).not.toHaveBeenCalled();
    await s.removeTab("retained");
    await nextTick();
    expect(calls).toHaveBeenCalledExactlyOnceWith(s.workspace, s.runtimeId, "claude",
      { action: "resume", has_open_tabs: false });
  });

  it.each(["get", "retry"])("resumes once even when %s returns waiting after closure", async action => {
    const s = setup();
    setTabState(s, "exited", "claude");
    const ui = useCcSwitchUiStore();
    const calls = vi.mocked(ipc.ccSwitchRouting);
    let finish!: () => void;
    const hold = new Promise<void>(resolve => { finish = resolve; });
    calls.mockResolvedValueOnce({ ...ROUTING("routing"), sync_pending: true, sync_state: "waiting_tabs" })
      .mockImplementation(async () => { await hold; return ROUTING("routing"); });
    const reading = ui.routing(s.workspace, s.runtimeId, "codex", { action });
    await s.removeTab("tab-1");
    await reading;
    await nextTick();
    const retry = ui.routing(s.workspace, s.runtimeId, "codex", { action: "retry" });
    finish();
    await retry;
    expect(calls).toHaveBeenCalledTimes(2);
    expect(calls).toHaveBeenLastCalledWith(s.workspace, s.runtimeId, "codex",
      { action: "resume", has_open_tabs: false });
  });
});
