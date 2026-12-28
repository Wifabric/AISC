import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { randomUUID } from "node:crypto";
import { setActivePinia, createPinia } from "pinia";
import type { Mock } from "vitest";
import { useRuntimeStore } from "../../../stores/runtime";

export const bundle = process.env.AISC_RESUME_BUNDLE;

export async function withNativeProvider(agent: "claude" | "codex", rpc: Mock<(op: string, args?: object) => Promise<unknown>>,
  run: (store: ReturnType<typeof useRuntimeStore>, sid: string) => Promise<void>, legacy = false) {
  const root = resolve("..");
  const child = spawn("docker", ["run", "-i", "--rm", "--pull", "never", "--network", "none",
    "--platform", "linux/amd64", "--add-host", "api.anthropic.com:127.0.0.1",
    "--add-host", "chatgpt.com:127.0.0.1", "--add-host", "api.openai.com:127.0.0.1",
    "-v", bundle + ":/bundle:ro", "-v", root + "/container:/product:ro",
    "-v", root + "/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro",
    "-v", root + "/container/lib:/usr/local/bin/lib:ro",
    "-v", root + "/src:/src:ro",
    "-v", root + "/tests/integration/docker:/tests:ro", "-v", root + "/config/versions.env:/versions.env:ro",
    "--entrypoint", "python3", "super-claude:latest", "-u", "/tests/replay_provider_resume.py", agent, ...(legacy ? ["legacy"] : [])]);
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
      queue = queue.then(async () => {
        child.stdin.write(JSON.stringify({ op, ...args }) + "\n");
        const reply = await receive();
        if (op === "turn" && process.env.AISC_PROVIDER_REPORT === "1") {
          const [node, number] = reply.attempts.at(-1);
          process.stderr.write("PROVIDER " + agent + " " + number + " " + node + "\n");
        }
        return reply;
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
    await run(s, sid);
  } finally {
    child.stdin.end();
  }
}
