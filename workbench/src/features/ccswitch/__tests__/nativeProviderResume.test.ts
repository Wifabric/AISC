import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { randomUUID } from "node:crypto";
import { setActivePinia, createPinia } from "pinia";
import { mount } from "@vue/test-utils";
import { expect, it, vi } from "vitest";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import CcSwitchUiTab from "../CcSwitchUiTab.vue";

const rpc = vi.hoisted(() => vi.fn());
vi.mock("../../../lib/ipc", () => ({
  logUiEvent: vi.fn(async () => undefined), getProviderStatus: vi.fn(), ackSessionExit: vi.fn(async () => ({})),
  ccSwitchTemplates: vi.fn(), pauseSessionInputs: () => () => {},
  ccSwitchProviders: () => rpc("list"),
  ccSwitchSwitch: (_: string, _rt: string, _a: string, target: string) => rpc("switch", { target }),
  ccSwitchRouting: (_: string, _rt: string, _a: string, request: object) => rpc("routing", { request }),
  liveSessionConversations: () => rpc("sessions"),
  conversationPreflight: (_: string, conversation: string) => rpc("preflight", { conversation }),
  closeSession: (sid: string) => rpc("close", { sid }),
  openSession: (_: string, sid: string, _a: string, _ws: string, _ch: unknown, conversation: string) =>
    rpc("open", { sid, conversation }),
}));
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));
vi.mock("@tauri-apps/plugin-dialog", () => ({
  confirm: vi.fn(async () => true),
  message: vi.fn(async (text: string) => console.log(text)),
}));

// Opt in with the Linux bundle. Only the IPC transport is substituted. The
// selector, workspace and pane state, adapter, PTYs and upstream requests are real.
const bundle = process.env.AISC_RESUME_BUNDLE;
it.skipIf(!bundle).each(["claude", "codex"] as const)("resumes %s across both providers", async agent => {
  const root = resolve("..");
  const child = spawn("docker", ["run", "-i", "--rm", "--pull", "never", "--network", "none",
    "--platform", "linux/amd64", "--add-host", "api.anthropic.com:127.0.0.1",
    "--add-host", "chatgpt.com:127.0.0.1", "--add-host", "api.openai.com:127.0.0.1",
    "-v", bundle + ":/bundle:ro", "-v", root + "/container:/product:ro",
    "-v", root + "/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro",
    "-v", root + "/container/lib:/usr/local/bin/lib:ro",
    "-v", root + "/tests/integration/docker:/tests:ro", "-v", root + "/config/versions.env:/versions.env:ro",
    "--entrypoint", "python3", "super-claude:latest", "-u", "/tests/replay_provider_resume.py", agent]);
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  child.stderr.on("data", chunk => {
    if (/Error|Traceback/.test(String(chunk))) console.error(String(chunk));
  });
  async function receive() {
    for (;;) {
      const line = await lines.next();
      if (line.done) throw new Error("Replay terminated");
      if (line.value.startsWith("RESULT ")) return JSON.parse(line.value.slice(7));
    }
  }
  try {
    let queue = Promise.resolve();
    rpc.mockImplementation((op, args) => {
      queue = queue.then(() => {
        child.stdin.write(JSON.stringify({ op, ...args }) + "\n");
        return receive();
      });
      return queue;
    });
    setActivePinia(createPinia());
    const s = useRuntimeStore();
    s.status = "ready";
    s.workspace = "test";
    s.runtimeId = await receive();
    const sid = randomUUID();
    await rpc("open", { sid });
    s.tabs = [{
      tabId: "tab", agent, title: agent, sessionId: sid, sessionState: "running", exit: null,
      savedTabId: null, tree: { kind: "pane", paneId: "pane", sessionType: agent }, activePaneId: "pane",
      panes: { pane: { sessionId: sid, sessionState: "running", exit: null } },
    }];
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
  } finally {
    child.stdin.end();
  }
}, 180000);
