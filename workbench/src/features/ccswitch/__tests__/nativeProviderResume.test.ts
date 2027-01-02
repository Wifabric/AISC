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

// Opt in with the Linux bundle. Only the IPC transport is substituted. The
// selector, workspace and pane state, adapter, PTYs and upstream requests are real.
it.skipIf(!bundle).each(["claude", "codex"] as const)("resumes %s across both providers", async agent => {
  await withNativeProvider(agent, rpc, async (s, sid) => {
    const tab = s.tabs[0]!;
    const first = await rpc("turn", { sid, number: 1 });
    expect(first.attempts).toEqual([["a", 1, false]]);
    const panel = mount(CcSwitchUiTab, { global: { plugins: [i18n] } });
    if (agent === "codex") await panel.get('button[aria-label="Codex"]').trigger("click");
    const wait = { timeout: 48000, interval: 250 };
    await vi.waitFor(() => expect(panel.get(".card.current .name").text()).toBe("a"), wait);
    for (const [node, number] of [["official", 2], ["b", 3]] as const) {
      const old = tab.sessionId;
      const button = panel.findAll(".card").find(card => node === "official"
        ? !["a", "b"].includes(card.get(".name").text()) : card.get(".name").text() === node)!;
      await button.get("button.start").trigger("click");
      await vi.waitFor(() => {
        expect(tab.sessionId).not.toBe(old);
        expect(tab.sessionState).toBe("running");
      }, wait);
      expect(s.tabs[0]).toBe(tab);
      const next = await rpc("turn", { sid: tab.sessionId, number });
      expect(next.conversation).toBe(first.conversation);
      expect(next.attempts).toHaveLength(number);
      expect(next.attempts.at(-1)).toEqual([node, number, true]);
      console.log(agent, "same conversation", next.attempts);
    }
    if (agent === "codex") {
      const { confirm, message } = await import("@tauri-apps/plugin-dialog");
      vi.mocked(confirm).mockClear();
      vi.mocked(message).mockClear();
      const hot = tab.sessionId;
      const card = (name: string) => panel.findAll(".card").find(c => c.get(".name").text() === name)!;
      await card("a").get("button.start").trigger("click");
      await vi.waitFor(() => {
        expect(panel.get(".card.current .name").text()).toBe("a");
        expect(card("a").get("button.start").attributes("disabled")).toBeUndefined();
      }, wait);
      expect(tab.sessionId).toBe(hot);
      const third = await rpc("turn", { sid: hot, number: 4 });
      expect(third.conversation).toBe(first.conversation);
      expect(third.attempts.at(-1)).toEqual(["a", 4, true]);
      // cc-switch 5.13 writes "a" here. The old custom rollout cannot
      // safely be resumed on the current route if the next switch fails.
      const official = panel.findAll(".card").find(c => !["a", "b"].includes(c.get(".name").text()))!;
      await official.get("button.start").trigger("click");
      await vi.waitFor(() => expect(message).toHaveBeenCalledTimes(1), wait);
      expect(confirm).not.toHaveBeenCalled();
      expect(tab.sessionId).toBe(hot);
      expect(panel.get(".card.current .name").text()).toBe("a");
      const retained = await rpc("turn", { sid: hot, number: 5 });
      expect(retained.conversation).toBe(first.conversation);
      expect(retained.attempts).toHaveLength(5);
      expect(retained.attempts.at(-1)).toEqual(["a", 5, true]);
      console.log(agent, "blocked unsafe resume", retained.attempts);
    }
    panel.unmount();
  });
}, 180000);
