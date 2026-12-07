/**
 * Stage 8e (CS-05/06): the cc-switch Provider UI tab.
 * Secret lifecycle is the point: the key lives in transient form state only,
 * is sent exactly once through the ipc channel, and is cleared immediately.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { useToastStore } from "../../../stores/toast";
import { nextTick } from "vue";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import * as ipc from "../../../lib/ipc";
import CcSwitchUiTab from "../CcSwitchUiTab.vue";
import type { CcSwitchProvidersResult } from "../../../types";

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
    has_api_key: i === 0, api_key_mask: i === 0 ? "****abcd" : "",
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

/** D-30: put an open (non-idle) tab on the runtime store. Only the fields
 * the official-direct guard reads matter here. */
function setTabState(s: ReturnType<typeof useRuntimeStore>, state: "idle" | "running"): void {
  s.tabs = [{
    tabId: "tab-1", agent: "claude", title: "Claude", sessionId: "sess-1",
    sessionState: state, exit: null, savedTabId: null,
    tree: { kind: "pane", paneId: "pane-1", sessionType: "claude" },
    activePaneId: "pane-1",
    panes: { "pane-1": { sessionId: "sess-1", sessionState: state, exit: null } },
  } as never];
}

beforeEach(() => {
  setActivePinia(createPinia());
  i18n.global.locale.value = "zh-CN";
  vi.clearAllMocks();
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
    setup();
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

  it("the 启用 button on a non-current row activates it (PP r2)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(RESULT(["deepseek", "zhipu"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    // Row 1 (zhipu) is not current — its dedicated 启用 button activates.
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

  it("the primary button reads 启用 (not 固定直连) in both locales (R3)", async () => {
    setup();
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    for (const btn of w.findAll(".card button.start")) {
      expect(btn.text()).toContain("启用");
      expect(btn.text()).not.toContain("固定直连");
    }
    expect(w.get(".hidden-note").text()).toContain("启用");
    expect(w.text()).not.toContain("固定直连");
    i18n.global.locale.value = "en-US";
    await nextTick();
    for (const btn of w.findAll(".card button.start")) {
      expect(btn.text()).toContain("Enable");
      expect(btn.text()).not.toContain("Pin provider");
    }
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

  it("the official card's 启用 offers cancel-proxy → official direct (PP r3)", async () => {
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
    // Cancel-proxy still flows the pseudo target to the adapter.
    expect(vi.mocked(ipc.ccSwitchSwitch).mock.calls[0]![3]).toBe("official");
    const toast = useToastStore();
    await vi.waitFor(() =>
      expect(toast.toasts.map((x) => x.message).join("|"))
        .toContain("default"));
    w.unmount();
  });

  it("refresh on the official-direct route reapplies it and reloads the provider status (D-20)", async () => {
    const s = setup();
    s.runtimeState = "running";
    const snap = RESULT(["deepseek", "zhipu"]);
    for (const p of snap.providers) p.is_current = false;
    snap.providers.push({
      id: "claude-official", name: "Claude Official", app_type: "claude",
      base_url: "", model: "", has_api_key: false, api_key_mask: "",
      is_current: true,
    });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snap);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snap);
    vi.mocked(ipc.getProviderStatus).mockResolvedValue({
      runtime_id: s.runtimeId!, agent: "claude",
      provider_id: "claude-official", provider_name: "Claude Official",
      route_mode: "official-direct", auth_status: "login_required",
      observed_at: "x",
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    // Official-direct is current → 刷新 re-applies it (the adapter clears
    // the local CLI login) instead of a plain list fetch.
    await (w.vm as any).refresh();
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    expect(vi.mocked(ipc.ccSwitchSwitch).mock.calls[0]![3]).toBe("official");
    // ... and the reloaded status flips the EXISTING re-login guide input
    // (GuidePane reads providerStatuses[agent].auth_status) to login_required.
    await vi.waitFor(() =>
      expect(s.providerStatuses.claude?.auth_status).toBe("login_required"));
    w.unmount();
  });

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

  it("re-activates the current official card idempotently, not as a login reset (R7)", async () => {
    setup();
    const snap = RESULT(["deepseek", "claude-official"]);
    snap.providers[0]!.is_current = false;
    snap.providers[1]!.base_url = "";
    snap.providers[1]!.is_current = true;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snap);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snap);
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(2));
    // The current official card keeps the same 启用 action as any Provider;
    // its row id (not the destructive "official" refresh target) is sent.
    await w.findAll(".card")[1]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch)
      .toHaveBeenCalledWith("C:\\ws", "11111111-2222-4333-8444-555555555555",
        "claude", "claude-official"));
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

  it("keeps the old route when the native Claude session is busy or unidentified", async () => {
    const s = setup();
    setTabState(s, "running");
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({ sessions: [] });
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    // Card 0 is the pinned official-direct entry.
    await w.findAll(".card")[0]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(vi.mocked(message).mock.calls[0]![0]).toContain("Claude Code");
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.closeSession).not.toHaveBeenCalled();
    w.unmount();
  });

  it.each([
    ["claude", true], ["claude", false], ["codex", true], ["codex", false],
  ] as const)("reconnects the original %s pane across official login, toOfficial=%s", async (agent, toOfficial) => {
    const s = setup();
    setTabState(s, "running");
    const snapshot = resultWithOfficial();
    const official = snapshot.providers[0]!;
    official.is_current = !toOfficial;
    snapshot.providers[1]!.is_current = toOfficial;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snapshot);
    const tab = s.tabs[0]!;
    tab.tree = { kind: "pane", paneId: "pane-1", sessionType: agent };
    tab.panes["pane-1"]!.resumeConversationId = "old-before-clear";
    const native = { session_id: "sess-1", agent, conversation_id: "actual", native_idle: true, managed_codex: true };
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({sessions: [native]});
    vi.mocked(ipc.closeSession).mockImplementation(async () => {
      s.onTabSessionExit("pane-1", "user_close", null);
      return {reason:"user_close", exit_code: null, finished_at_ms: 1};
    });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    if (agent === "codex") await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await w.findAll(".card")[toOfficial ? 0 : 1]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.openSession).toHaveBeenCalledTimes(1));
    expect(ipc.conversationPreflight).toHaveBeenCalledWith(s.workspace, "actual", agent);
    expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith(s.workspace, s.runtimeId, agent, toOfficial ? `${agent}-official` : "deepseek");
    expect(vi.mocked(ipc.openSession).mock.calls[0]!.slice(5)).toEqual(["actual", false]);
    expect(s.tabs[0]).toBe(tab);
    expect(tab.sessionState).toBe("running");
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

  async function legacyPicker(neighbors = false) {
    const store = setup();
    setTabState(store, "running");
    const pane = store.tabs[0]!.panes["pane-1"]!;
    store.tabs[0]!.tree = { kind: "pane", paneId: "pane-1", sessionType: "codex" };
    Object.assign(pane, { topicId: "old-topic", openingPrompt: "private topic context" });
    const snapshot = resultWithOfficial();
    snapshot.providers[1]!.is_current = false;
    snapshot.providers[0]!.is_current = true;
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(snapshot);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snapshot);
    const live = { agent: "codex", state: "running", session_id: "sess-1", conversation_id: "legacy",
      native_idle: true, managed_codex: false, legacy_openai: true };
    const sessions = [live];
    if (neighbors) {
      for (const [id, agent, managed] of [["other-old", "codex", false], ["managed", "codex", true], ["claude", "claude", false]] as const) {
        const other = { sessionId: id, sessionState: "running" as const, exit: null };
        store.tabs.push({...store.tabs[0]!, tabId: id, title: id, agent, ...other, activePaneId: id,
          tree: { kind: "pane", paneId: id, sessionType: agent }, panes: { [id]: other }});
        sessions.push({...live, agent, session_id: id, conversation_id: id, managed_codex: managed, legacy_openai: !managed});
      }
    }
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({sessions});
    vi.mocked(ipc.closeSession).mockResolvedValue({reason: "user_close", exit_code: null, finished_at_ms: 1});
    vi.mocked(ipc.createCodexThread).mockResolvedValue({ conversation_id: "new-native" });
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await w.get('button[aria-label="Codex"]').trigger("click");
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    const activate = async () => {
      await vi.waitFor(() => expect(w.findAll(".card")[1]!.get("button.start").attributes("disabled")).toBeUndefined());
      await w.findAll(".card")[1]!.get("button.start").trigger("click");
      await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(true));
    };
    await activate();
    expect(w.get(".context-picker").text()).toContain("deepseek");
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    return { w, store, pane, live, activate };
  }

  it("cancels from the provider card, then starts exactly one empty native thread on a fresh confirmation", async () => {
    const { w, pane, activate, store } = await legacyPicker();
    await w.get(".context-picker button").trigger("click");
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(false));
    expect(pane.sessionState).toBe("running");
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    await activate();
    const button = w.get(".context-picker button.primary");
    await Promise.all([button.trigger("click"), button.trigger("click")]);
    await vi.waitFor(() => expect(ipc.openSession).toHaveBeenCalledTimes(1));
    expect(ipc.conversationRead).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).toHaveBeenCalledExactlyOnceWith(store.workspace, store.runtimeId, "deepseek", "", undefined);
    expect(vi.mocked(ipc.openSession).mock.calls[0]!.slice(5)).toEqual(["new-native", false]);
    expect(pane.topicId).toBeUndefined();
    expect(pane.openingPrompt).toBeUndefined();
    expect(store.findLiveResumeTab("legacy")).toBeNull();
    w.unmount();
  });

  it("loads scoped pages, edits selected messages, and retries a failed pane open using the created ID", async () => {
    const { w, store, pane } = await legacyPicker();
    const page = {schema: "", agent: "codex" as const, conversation_id: "legacy", file_size: 50, total: 3,
      start: 1, malformed_lines: 0, degraded_reason: null};
    vi.mocked(ipc.conversationRead).mockResolvedValueOnce({...page, messages: [
      {ordinal: 1, kind: "message", role: "assistant", text: "unselected"},
      {ordinal: 2, kind: "tool_result", role: "tool", text: "private tool"},
    ]}).mockResolvedValueOnce({...page, start: 0, messages: [
      {ordinal: 0, kind: "message", role: "user", text: "selected, redact tail"},
    ]});
    await w.get('input[value="messages"]').setValue();
    await vi.waitFor(() => expect(w.findAll('input[type="checkbox"]')).toHaveLength(1));
    await w.get(".context-picker button").trigger("click");
    await vi.waitFor(() => expect(w.findAll('input[type="checkbox"]')).toHaveLength(2));
    expect(ipc.conversationRead).toHaveBeenLastCalledWith(store.workspace, "legacy", "codex", 50, 1);
    await w.findAll('input[type="checkbox"]')[0]!.setValue(true);
    await w.findAll(".context-picker button").find(b => b.text() === "编辑摘录")!.trigger("click");
    expect(w.get("textarea").element.value).toBe("selected, redact tail");
    await w.get("textarea").setValue("selected");
    expect(w.get(".context-picker pre").text()).toBe("selected");
    vi.mocked(ipc.openSession).mockRejectedValueOnce(new Error("PTY failed"));
    await w.get(".context-picker button.primary").trigger("click");
    await vi.waitFor(() => expect(pane.sessionState).toBe("failed"));
    expect(ipc.createCodexThread).toHaveBeenCalledExactlyOnceWith(store.workspace, store.runtimeId, "deepseek", "selected", undefined);
    store.reopenTab("tab-1");
    await vi.waitFor(() => expect(pane.sessionState).toBe("running"));
    expect(vi.mocked(ipc.openSession).mock.calls.map(args => args[5])).toEqual(["new-native", "new-native"]);
    expect(ipc.createCodexThread).toHaveBeenCalledTimes(1);
    w.unmount();
  });

  it.each(["workspace", "thread", "provider"] as const)("abandons a stale %s before stopping or creating anything", async cause => {
    const { w, store, live } = await legacyPicker();
    if (cause === "workspace") store.workspace = "C:\\other";
    else {
      if (cause === "thread") vi.mocked(ipc.liveSessionConversations).mockResolvedValue({sessions: [{...live, conversation_id: "new-after-clear"}]});
      if (cause === "provider") vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["different"]));
      await w.get(".context-picker button.primary").trigger("click");
    }
    await vi.waitFor(() => expect(w.find(".context-picker").exists()).toBe(false));
    await vi.waitFor(() => expect(w.get(".agent-toggle button").attributes("disabled")).toBeUndefined());
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
    w.unmount();
  });

  it("retains the old native ID after an unconfirmed create and never resends the selection", async () => {
    const { w, pane } = await legacyPicker();
    vi.mocked(ipc.createCodexThread).mockRejectedValueOnce(new Error("lost response"));
    await w.get(".context-picker button.primary").trigger("click");
    const { message } = await import("@tauri-apps/plugin-dialog");
    await vi.waitFor(() => expect(message).toHaveBeenCalled());
    expect(vi.mocked(message).mock.calls[0]![0]).toContain("工作记录");
    expect(pane).toMatchObject({ resumeConversationId: "legacy", sessionState: "exited", topicId: "old-topic" });
    expect(ipc.createCodexThread).toHaveBeenCalledTimes(1);
    expect(ipc.openSession).not.toHaveBeenCalled();
    w.unmount();
  });

  it("shows all affected Codex panes, creates only for the chosen source, and leaves Claude live", async () => {
    const { w, store, pane } = await legacyPicker(true);
    expect(w.get(".context-picker").text()).toContain("另外 1 条旧官方对话");
    expect(w.get(".context-picker").text()).toContain("另外 1 条受管");
    await w.get(".context-picker select").setValue("other-old");
    await w.get(".context-picker button.primary").trigger("click");
    await vi.waitFor(() => expect(ipc.openSession).toHaveBeenCalledTimes(2));
    expect(pane).toMatchObject({resumeConversationId: "legacy", sessionState: "exited"});
    expect(store.tabs.find(t => t.tabId === "managed")!.panes.managed?.resumeConversationId).toBe("managed");
    expect(store.tabs.find(t => t.tabId === "claude")!.panes.claude?.sessionId).toBe("claude");
    expect(ipc.closeSession).not.toHaveBeenCalledWith("claude");
    expect(ipc.createCodexThread).toHaveBeenCalledTimes(1);
    expect(store.activeTabId).toBe("other-old");
    w.unmount();
  });

  it("rejects an unowned active Codex session that appeared while choosing context", async () => {
    const { w, live } = await legacyPicker();
    vi.mocked(ipc.liveSessionConversations).mockResolvedValue({sessions: [live, {...live, session_id: "other-window"}]});
    await w.get(".context-picker button.primary").trigger("click");
    const { message } = await import("@tauri-apps/plugin-dialog");
    await vi.waitFor(() => expect(message).toHaveBeenCalled());
    expect(ipc.closeSession).not.toHaveBeenCalled();
    expect(ipc.createCodexThread).not.toHaveBeenCalled();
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

  it("blocks refresh on an official-direct route while tabs are open (D-30)", async () => {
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
    await (w.vm as any).refresh();
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it("blocks a third-party switch while the conversation stays open (D-20)", async () => {
    const s = setup();
    setTabState(s, "running");
    const tab = s.tabs[0]!;
    const snapshot = RESULT(["zhipu", "deepseek"]);
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(snapshot);
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await w.findAll(".card")[1]!.find("button.start").trigger("click");
    // D-20 subitem 1: an open tab blocks the switch with a close-first prompt.
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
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

  it("keeps unrelated engine tabs open when selecting an official provider", async () => {
    const s = setup();
    setTabState(s, "running");
    const tab = s.tabs[0]!;
    tab.tree = { kind: "pane", paneId: "pane-1", sessionType: "codex" };
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card")).toHaveLength(3));
    await w.findAll(".card")[0]!.get("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledWith(s.workspace, s.runtimeId, "claude", "official"));
    expect(s.tabs[0]?.sessionState).toBe("running");
    w.unmount();
  });

  it("treats idle tabs as closed — official direct still switches (D-30)", async () => {
    const s = setup();
    setTabState(s, "idle");
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(resultWithOfficial());
    vi.mocked(ipc.ccSwitchSwitch).mockResolvedValue(resultWithOfficial());
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(3));
    await w.findAll(".card")[0]!.find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchSwitch).toHaveBeenCalledTimes(1));
    expect(message).not.toHaveBeenCalled();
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
function ROUTING(mode: "direct" | "routing" | "aggregate") {
  return {
    mode,
    active: true,
    providers: [{
      id: "deepseek", name: "deepseek", models: ["m1"], current: true,
      enabled: true, official: false, queue_enabled: true, policy: "inherit" as const,
    }],
    rules: { m1: ["deepseek"] },
  };
}

describe("CcSwitchUiTab routing mode segmented control (R4)", () => {
  it("shows the three modes as an always-visible segmented control and switches mode", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, _agent, request) =>
        ROUTING((request as { mode?: "direct" | "routing" | "aggregate" }).mode ?? "direct"),
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[0]?.attributes("aria-checked")).toBe("true"));

    // The control is lifted OUT of the <details> fold — always visible.
    expect(w.find("details .mode-switch").exists()).toBe(false);
    const segs = w.findAll(".mode-switch button");
    expect(segs.map((b) => b.text())).toEqual(["直连", "路由", "聚合"]);
    // R10-1: shadcn-style segmented control — each segment names its mode.
    expect(segs.map((b) => b.attributes("data-mode")))
      .toEqual(["direct", "routing", "aggregate"]);
    expect(segs[0]!.classes()).toContain("active");
    expect(segs[0]!.attributes("aria-checked")).toBe("true");
    expect(segs[1]!.attributes("aria-checked")).toBe("false");

    await segs[1]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "mode", mode: "routing" },
    ));
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[1]!.attributes("aria-checked")).toBe("true"));
    w.unmount();
  });

  it("keeps an independent global selection per engine (Claude / Codex)", async () => {
    setup();
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, agent, request) => {
        const r = request as { action?: string; mode?: "direct" | "routing" | "aggregate" };
        if (r.action === "mode") return ROUTING(r.mode!);
        return ROUTING(agent === "codex" ? "aggregate" : "direct");
      },
    );
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[0]!.attributes("aria-checked")).toBe("true"));

    // Codex was persisted in aggregate mode independently of Claude.
    await w.findAll(".agent-toggle button")[1]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "codex", { action: "get" },
    ));
    await vi.waitFor(() =>
      expect(w.findAll(".mode-switch button")[2]!.attributes("aria-checked")).toBe("true"));

    // Switching Codex to direct must be addressed to the codex engine only.
    await w.findAll(".mode-switch button")[0]!.trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "codex",
      { action: "mode", mode: "direct" },
    ));
    w.unmount();
  });
});

/** R5: a stateful routing IPC fake so per-mode candidate pools, multi-select
 * and the global fallback order are observable through the real component. */
function routingHarness(
  initialMode: "direct" | "routing" | "aggregate",
  providers: { id: string; name: string; models: string[]; current?: boolean;
    routing?: boolean; aggregate?: boolean; official?: boolean }[],
) {
  let mode = initialMode;
  const pools = providers.map((p) => ({ ...p }));
  const enabled = (p: typeof pools[number]) => mode === "direct"
    ? Boolean(p.current)
    : Boolean(p.current) || Boolean(mode === "routing" ? p.routing : p.aggregate);
  const snapshot = () => ({
    mode, active: true,
    providers: pools.map((p) => ({
      id: p.id, name: p.name, models: p.models, current: Boolean(p.current),
      enabled: enabled(p), official: Boolean(p.official), queue_enabled: false,
      policy: (enabled(p) ? "enabled" : "disabled") as "enabled" | "disabled",
    })),
    rules: { m1: [pools[0]!.id] },
  });
  const fn = vi.fn(async (_ws: string, _rt: string, _agent: string, request: unknown) => {
    const r = request as { action?: string; mode?: typeof mode;
      provider?: string; policy?: string; order?: string[] };
    if (r.action === "mode") mode = r.mode!;
    if (r.action === "eligibility") {
      const target = pools.find((p) => p.id === r.provider)!;
      if (r.mode === "routing") target.routing = r.policy === "enabled";
      else target.aggregate = r.policy === "enabled";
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

describe("CcSwitchUiTab routing/aggregate candidate pool (R5)", () => {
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
      { action: "eligibility", mode: "routing", provider: "a", policy: "enabled" },
    ));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(true));

    await cardNamed(w, "b").find("button.start").trigger("click");
    await vi.waitFor(() => expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(true));

    // Stopping one provider must not clear the other's pool membership.
    await cardNamed(w, "a").find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "eligibility", mode: "routing", provider: "a", policy: "disabled" },
    ));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(false));
    expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(true);
    w.unmount();
  });

  it("keeps the routing and aggregate pools independent across mode switches (R5)", async () => {
    setup();
    const h = routingHarness("aggregate", [
      { id: "a", name: "Alpha", models: ["m1"], aggregate: true },
      { id: "b", name: "Beta", models: ["m1"], routing: true },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(true));
    expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(false);

    // Routing pool is separate: only B is enabled there.
    await w.findAll(".mode-switch button")[1]!.trigger("click");
    await vi.waitFor(() => expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(true));
    expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(false);

    // Enabling A for routing must not write aggregate's pool.
    await cardNamed(w, "a").find("button.start").trigger("click");
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(true));

    // Back to aggregate: B is still off there, A still on.
    await w.findAll(".mode-switch button")[2]!.trigger("click");
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[2]!.attributes("aria-checked")).toBe("true"));
    await vi.waitFor(() => expect(cardNamed(w, "a").find(".badge.enabled").exists()).toBe(true));
    expect(cardNamed(w, "b").find(".badge.enabled").exists()).toBe(false);
    w.unmount();
  });

  it("keeps the official subscription out of the aggregate pool (D-20 subitem 6)", async () => {
    setup();
    const h = routingHarness("aggregate", [
      { id: "claude-official", name: "Claude Official", models: ["m1"], official: true },
      { id: "third", name: "Third", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(
      RESULT(["claude-official", "third"]));
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    // The official subscription is direct-only: no 启用 action in aggregate.
    const official = cardNamed(w, "claude-official");
    expect(official.find(".badge.enabled").exists()).toBe(false);
    expect(official.find("button.start").attributes("disabled")).toBeDefined();

    // Third-party candidates still toggle normally.
    await cardNamed(w, "third").find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "eligibility", mode: "aggregate", provider: "third", policy: "enabled" },
    ));
    await vi.waitFor(() => expect(
      cardNamed(w, "third").find(".badge.enabled").exists()).toBe(true));
    w.unmount();
  });
});

describe("CcSwitchUiTab card enable follows the active mode (review 误1)", () => {
  it("card 启用 toggles the routing/aggregate candidate pool instead of current (误1)", async () => {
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
      { action: "eligibility", mode: "routing", provider: "alpha", policy: "enabled" },
    ));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(alpha().find(".badge.enabled").exists()).toBe(true));

    // Aggregate mode: the same card writes the aggregate pool, never current.
    await w.findAll(".mode-switch button")[2]!.trigger("click");
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[2]!.attributes("aria-checked")).toBe("true"));
    await alpha().find("button.start").trigger("click");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "eligibility", mode: "aggregate", provider: "alpha", policy: "enabled" },
    ));
    expect(ipc.ccSwitchSwitch).not.toHaveBeenCalled();
    w.unmount();
  });

  it("removes the per-model routing editor and aggregate candidate pool (R10-2)", async () => {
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
  it("blocks a connection-mode switch while a tab is open", async () => {
    const s = setup();
    setTabState(s, "running");
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(
      async (_ws, _rt, _agent, request) => {
        const r = request as { action?: string; mode?: "direct" | "routing" | "aggregate" };
        return ROUTING(r.action === "mode" ? r.mode! : "direct");
      },
    );
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(
      w.findAll(".mode-switch button")[0]?.attributes("aria-checked")).toBe("true"));

    await w.findAll(".mode-switch button")[1]!.trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchRouting).not.toHaveBeenCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "mode", mode: "routing" },
    );
    expect(w.findAll(".mode-switch button")[0]!.attributes("aria-checked")).toBe("true");
    w.unmount();
  });

  it("blocks enabling a routing/aggregate candidate while a tab is open", async () => {
    const s = setup();
    setTabState(s, "running");
    const h = routingHarness("routing", [
      { id: "a", name: "Alpha", models: ["m1"] },
      { id: "b", name: "Beta", models: ["m1"] },
    ]);
    vi.mocked(ipc.ccSwitchRouting).mockImplementation(h.fn);
    vi.mocked(ipc.ccSwitchProviders).mockResolvedValue(RESULT(["a", "b"]));
    const { message } = await import("@tauri-apps/plugin-dialog");
    const w = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await vi.waitFor(() => expect(w.findAll(".card").length).toBe(2));

    await cardNamed(w, "a").find("button.start").trigger("click");
    await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1));
    expect(ipc.ccSwitchRouting).not.toHaveBeenCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "eligibility", mode: "routing", provider: "a", policy: "enabled" },
    );
    w.unmount();
  });

  it("disables the official card's 启用 in routing/aggregate (subitem 6)", async () => {
    setup();
    const h = routingHarness("aggregate", [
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
    expect(official.attributes("title")).toContain("直连");
    expect(cardNamed(w, "third").find("button.start").attributes("disabled"))
      .toBeUndefined();
    w.unmount();
  });
});

describe("CcSwitchUiTab list-view highlight (R10-1)", () => {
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
    expect(card("beta").find(".badge.enabled").exists()).toBe(false);
    w.unmount();
  });

  it("renders cards in the routing snapshot order, not the store's first-seen order (R10-2)", async () => {
    setup();
    const h = routingHarness("aggregate", [
      { id: "alpha", name: "Alpha", models: ["m1"], aggregate: true },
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
      w.findAll(".mode-switch button")[2]!.attributes("aria-checked")).toBe("true"));
    expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["alpha", "beta", "gamma"]);
    w.unmount();
  });
});

describe("CcSwitchUiTab drag reorder (R10-2)", () => {
  it("dragging a card onto another persists the new global fallback order", async () => {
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
      cardNamed(w, "alpha").find(".drag-handle").exists()).toBe(true));

    // Drag Alpha (first) onto Gamma (last): it lands after Gamma.
    await cardNamed(w, "alpha").find(".drag-handle").trigger("dragstart");
    await cardNamed(w, "gamma").trigger("dragover");
    await cardNamed(w, "gamma").trigger("drop");
    await vi.waitFor(() => expect(ipc.ccSwitchRouting).toHaveBeenLastCalledWith(
      "C:\\ws", "11111111-2222-4333-8444-555555555555", "claude",
      { action: "reorder", order: ["beta", "gamma", "alpha"] },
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
      { action: "reorder", order: ["alpha", "gamma", "beta"] },
    ));
    await vi.waitFor(() => expect(w.findAll(".card .name").map((n) => n.text()))
      .toEqual(["alpha", "gamma", "beta"]));
    w.unmount();
  });
});
