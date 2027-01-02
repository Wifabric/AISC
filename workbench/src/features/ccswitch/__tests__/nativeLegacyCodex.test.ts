import { mount } from "@vue/test-utils";
import { expect, it, vi } from "vitest";
import { i18n } from "../../../i18n";
import { bundle, withNativeProvider } from "./nativeProvider";
import CcSwitchUiTab from "../CcSwitchUiTab.vue";

const rpc = vi.hoisted(() => vi.fn());
vi.mock("../../../lib/ipc", async () => (await import("./providerIpc")).providerIpc(rpc));
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));
vi.mock("@tauri-apps/plugin-dialog", () => ({
  confirm: vi.fn(async () => true),
  message: vi.fn(async (text: string) => console.log(text)),
}));

const wait = { timeout: 48000, interval: 200 };
it.skipIf(!bundle)("protects the original Codex rollout and sends only the edited selection", async () => {
  await withNativeProvider("codex", rpc, async (s, sid) => {
    const tab = s.tabs[0]!;
    const first = await rpc("turn", { sid, number: 1, suffix: " unselected" });
    const conversation = first.conversation;
    await rpc("turn", { sid, number: 2, suffix: " selected edited-away" });
    await rpc("enable-history", { conversation });
    const panel = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await panel.get('button[aria-label="Codex"]').trigger("click");
    const card = (name: string) => panel.findAll(".card").find(c => name === "official"
      ? !["a", "b"].includes(c.get(".name").text()) : c.get(".name").text() === name)!;
    async function choose() {
      await vi.waitFor(() => expect(card("a").get("button.start").attributes("disabled")).toBeUndefined(), wait);
      await card("a").get("button.start").trigger("click");
      await vi.waitFor(() => expect(panel.find(".context-picker").exists()).toBe(true), wait);
      await panel.get('input[value="messages"]').setValue();
      const entry = () => panel.findAll(".entry").find(e => e.text().includes("edited-away"))!;
      await vi.waitFor(() => expect(entry()).toBeDefined(), wait);
      await entry().get("input").setValue(true);
      await panel.get(".entry + button").trigger("click");
      await panel.get("textarea").setValue("selected final");
      expect(panel.get("pre").text()).toBe("selected final");
    }
    await choose();
    await panel.get(".context-picker button:not(.primary)").trigger("click");
    expect(tab.sessionId).toBe(sid);
    expect(await rpc("audit", { conversation })).toEqual([]);
    expect(rpc.mock.calls.some(([op]) => ["close", "create", "switch"].includes(op))).toBe(false);
    await choose();
    await panel.get(".context-picker .primary").trigger("click");
    await vi.waitFor(() => {
      expect(tab.sessionId).not.toBe(sid);
      expect(tab.sessionState).toBe("running");
    }, wait);
    expect(s.tabs[0]).toBe(tab);
    expect(tab.resumeConversationId).not.toBe(conversation);
    expect(await rpc("audit", { conversation })).toEqual([]);
    const fresh = await rpc("turn", { sid: tab.sessionId, number: 3 });
    expect(fresh.conversation).toBe(tab.resumeConversationId);
    expect(fresh.attempts).toEqual([["official", 1, false], ["official", 2, true], ["a", 3, false]]);
    const sent = await rpc("audit", { conversation });
    expect(sent.filter((row: { primary: boolean }) => row.primary)).toHaveLength(1);
    await rpc("close", { sid: tab.sessionId });
    s.tabs = [];
    await card("official").get("button.start").trigger("click");
    await vi.waitFor(() => expect(card("official").classes()).toContain("current"), wait);
    const restored = crypto.randomUUID();
    await rpc("open", { sid: restored, conversation });
    const result = await rpc("turn", { sid: restored, number: 4 });
    expect(result.conversation).toBe(conversation);
    expect(result.attempts.at(-1)).toEqual(["official", 4, true]);
    console.log("legacy Codex", result.attempts, "audited third-party requests", sent);
    panel.unmount();
  }, true);
}, 180000);

it.skipIf(!bundle)("restores custom on the original relay only after closing a hot-switched tab", async () => {
  await withNativeProvider("codex", rpc, async (s, sid) => {
    const { conversation } = await rpc("turn", { sid, number: 1 });
    const panel = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    await panel.get('button[aria-label="Codex"]').trigger("click");
    async function switchTo(name: string) {
      const card = () => panel.findAll(".card").find(c => c.get(".name").text() === name)!;
      await vi.waitFor(() => expect(card().get("button.start").attributes("disabled")).toBeUndefined(), wait);
      await card().get("button.start").trigger("click");
      await vi.waitFor(() => {
        expect(card().classes()).toContain("current");
        expect(card().get("button.start").attributes("disabled")).toBeUndefined();
      }, wait);
    }
    await switchTo("b");
    expect((await rpc("turn", { sid, number: 2 })).conversation).toBe(conversation);
    await rpc("close", { sid });
    s.tabs = [];
    const denied = crypto.randomUUID();
    expect(await rpc("open", { sid: denied, conversation, blocked: true })).toEqual({ blocked: true });
    await rpc("close", { sid: denied });
    await switchTo("a");
    const restored = crypto.randomUUID();
    await rpc("open", { sid: restored, conversation });
    const result = await rpc("turn", { sid: restored, number: 3 });
    expect(result.conversation).toBe(conversation);
    expect(result.attempts).toEqual([["a", 1, false], ["b", 2, true], ["a", 3, true]]);
    await rpc("close", { sid: restored });
    await rpc("restart-runtime");
    expect(await rpc("open", { sid: crypto.randomUUID(), conversation, blocked: true })).toEqual({ blocked: true });
    console.log("custom restored", result.attempts, "other relay and expired runtime blocked");
    panel.unmount();
  });
}, 180000);
