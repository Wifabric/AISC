import { once } from "node:events";
import { createInterface } from "node:readline";
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { clearMocks, mockIPC } from "@tauri-apps/api/mocks";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { expect, it } from "vitest";
import { nextTick } from "vue";
import { i18n } from "../../../i18n";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import WorkRecordsView from "../../workspace-explorer/WorkRecordsView.vue";
import ConversationViewer from "../ConversationViewer.vue";

// Keep the real protocol-4 reader resident across clicks, as Workbench does.
// Each request keeps the original 15s deadline including pipe transport.
function startCli(cwd: string, env: NodeJS.ProcessEnv) {
  const proc = spawn(process.platform === "win32" ? "python" : "python3",
    ["-m", "aisc", "serve", "--stdio"], { cwd, env, windowsHide: true });
  const lines = createInterface({ input: proc.stdout })[Symbol.asyncIterator]();
  const closed = once(proc, "close");
  let sequence = 0;
  let queue = Promise.resolve();
  async function frame() {
    const line = await lines.next();
    if (line.done) throw new Error("serve closed before replying");
    return JSON.parse(line.value);
  }
  function request(argv: string[], stdin?: string) {
    const result = queue.then(async () => {
      const timer = setTimeout(() => proc.kill(), 15000);
      try {
        const id = String(++sequence);
        if (id === "1") expect((await frame()).serve_protocol).toBe(4);
        proc.stdin.write(JSON.stringify({ id, op: "cli", args: { argv, stdin } }) + "\n");
        const reply = await frame();
        expect(reply.id).toBe(id);
        expect(reply.envelope.errors).toEqual([]);
        return reply.envelope.data;
      } finally { clearTimeout(timer); }
    });
    queue = result.then(() => {});
    return result;
  }
  async function settle() {
    // A completed read can enqueue the next title segment or export page.
    let last;
    do {
      await flushPromises();
      last = queue;
      await last;
      await flushPromises();
    } while (last !== queue);
  }
  return { request, settle, async stop() { proc.stdin.end(); await closed; } };
}

it.each(["claude", "codex"] as const)("shows the same %s input in the CLI list and the Workbench reader", async agent => {
  const temp = mkdtempSync(join(tmpdir(), "aisc-history-"));
  let viewer: VueWrapper | undefined;
  let list: VueWrapper | undefined;
  let cli: ReturnType<typeof startCli> | undefined;
  try {
    const workspace = join(temp, "workspace");
    const data = join(temp, "data");
    mkdirSync(workspace);
    mkdirSync(data);
    const root = resolve(process.cwd(), "..");
    const env = { ...process.env, AISC_DATA_ROOT: data, PYTHONPATH: join(root, "src"), PYTHONUTF8: "1" };
    const python = (...args: string[]) => execFileSync(process.platform === "win32" ? "python" : "python3", args, {
      cwd: root, encoding: "utf8", timeout: 15000, env, maxBuffer: 5000000,
    });
    const folder = join(python("-c", [
      "import sys", "from pathlib import Path", "from aisc.application.data_root import DataRootResolver",
      "print(DataRootResolver().resolve(Path(sys.argv[1])).workspace_dir)",
    ].join("\n"), workspace).trim(), agent, agent === "claude" ? "projects" : "sessions");
    mkdirSync(folder, { recursive: true });
    const path = join(folder, agent === "claude" ? "c8931e67-2321-492d-8557-4158e3ef2ee7.jsonl"
      : "rollout-2026-12-28T11-13-07-01a04ca9-d3f6-7021-b9e7-50d48d818c65.jsonl");
    const rows = agent === "codex"
      ? readFileSync(join(root, "tests/fixtures/conversation/codex_image.jsonl"), "utf8").trim().split("\n")
      : [
      "<command-name>/demo</command-name>\n<command-args>one\n  中文</command-args>",
      [{ type: "text", text: "before" }, { type: "document", filename: "a.pdf Bearer synthetic-token", url: "a.pdf" },
        { type: "text", text: "after" }],
      "<command-args>remaining</command-args>",
    ].map(content => JSON.stringify({ type: "user", message: { role: "user", content } }));
    const large = "😀中文\n".repeat(66000) + "  <img src=x> & [REDACTED]";
    const raw = large.replace("[REDACTED]", "Bearer synthetic-token");
    rows.unshift(JSON.stringify(agent === "claude" ? { type: "user", message: { content: raw } }
      : { type: "user", text: raw }));
    const pasted = "<skill><name>手写</name></skill>\n  # AGENTS.md";
    function skill(id: string, parent: string, name: string, body: string) {
      const content = "<skill>\n<name>" + name + "</name>\n<body>" + body + "</body>\n</skill>";
      return JSON.stringify(agent === "claude"
        ? { type: "user", isMeta: true, uuid: id, parentUuid: parent, message: { content } }
        : { type: "response_item", payload: { type: "message", role: "user", id, parent_id: parent, content,
            internal_chat_message_metadata_passthrough: { content_item_kinds: ["skills.selected_skill_instructions"] } } });
    }
    rows.push(JSON.stringify(agent === "claude"
      ? { type: "user", isMeta: true, message: { content: "internal context" } }
      : { type: "response_item", payload: { type: "message", role: "user", content: "internal context",
          internal_chat_message_metadata_passthrough: { content_item_kinds: ["agents_md.instructions"] } } }),
      JSON.stringify(agent === "claude"
        ? { type: "user", uuid: "q", message: { content: pasted } }
        : { type: "event_msg", payload: { type: "user_message", message: pasted, message_id: "q" } }),
      skill("s1", "q", "outer", "archived <img src=x> Bearer synthetic-token end"),
      skill("s2", "s1", "nested", "n".repeat(70000) + "last segment"),
      skill("s3", "q", "outer", "third call"));
    writeFileSync(path, rows.join("\n"));
    const orphanPath = path.replace(agent === "claude" ? "2ee7.jsonl" : "8c65.jsonl", "abcd.jsonl");
    writeFileSync(orphanPath, skill("orphan", "unknown", "archived-only", "standalone"));
    // Substitute only the native shell. The Pinia actions and IPC wrappers
    // invoke real source CLI commands against the same redirected data root.
    const copied: string[] = [];
    let markdown = "";
    let imported = "";
    let pages = 0;
    cli = startCli(root, env);
    const { request, settle } = cli;
    mockIPC(async (cmd, payload) => {
      const args = payload as Record<string, string>;
      if (cmd === "plugin:clipboard-manager|write_text") { copied.push(args.text); return; }
      if (cmd === "work_record_list" || cmd === "work_record_reconcile") {
        return request(["work-record", cmd === "work_record_list" ? "list" : "reconcile", "--workspace", args.workspace, "--format", "json"]);
      }
      if (cmd === "conversation_export_markdown") {
        markdown = "";
        pages = 0;
        let cursor = "start";
        while (cursor) {
          const page = await request(["conversation", "read", "--agent", args.agent,
            "--workspace", args.workspace, "--conversation-id", args.conversationId,
            "--markdown-cursor", cursor, "--format", "json"]);
          markdown += page.markdown;
          pages++;
          cursor = page.next;
        }
        return "sample.md";
      }
      if (cmd === "conversation_import") {
        const data = await request(["conversation", "import", "--agent", args.agent,
          "--workspace", args.workspace, "--format", "json"], markdown);
        imported = data.conversation_id;
        return data;
      }
      if (cmd === "conversation_rename") {
        return request(["conversation", "rename", "--agent", args.agent, "--workspace", args.workspace,
          "--conversation-id", args.conversationId, "--title", args.title, "--format", "json"]);
      }
      const argv = ["conversation", cmd === "conversation_list" ? "list" : "read",
        "--workspace", args.workspace, "--format", "json"];
      if (cmd === "conversation_read") {
        if (args.cursor) argv.push("--cursor", args.cursor);
        argv.push("--agent", args.agent, "--conversation-id", args.conversationId, "--tail", String(args.tail));
      } else if (cmd !== "conversation_list") throw new Error(cmd);
      return request(argv);
    });
    const pinia = createPinia();
    setActivePinia(pinia);
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = workspace;
    await explorer.loadConversations();
    expect(explorer.conversationsError).toBeNull();
    const item = explorer.conversations.find(c => c.title_cursor)!;
    const expected = "[$demo](/sample/SKILL.md)\n  test";
    expect(item.title_cursor).toBeTruthy();
    expect(item.title).toBe(large.slice(0, 320));
    list = mount(WorkRecordsView, { props: { workspace }, global: { plugins: [pinia, i18n] } });
    await settle();
    const row = () => list!.get('[data-record-key="' + agent + ':' + item.conversation_id + '"]');
    await row().trigger("click");
    viewer = mount(ConversationViewer, { attachTo: document.body, global: { plugins: [pinia, i18n] } });
    await settle();
    const click = async (selector: string) => {
      const button = document.querySelector<HTMLButtonElement>(selector);
      expect(button, selector).toBeTruthy();
      button!.click();
      await settle();
    };
    await click(".cv-title-toggle");
    expect(document.querySelector(".cv-full-title")?.textContent).toBe(large);
    expect(document.querySelector(".cv-head img")).toBeNull();
    await click(".cv-title-copy");
    expect(copied).toEqual([large]);
    await click(".cv-title-toggle");
    expect(document.body.textContent).not.toContain("internal context");
    const buttons = document.querySelectorAll<HTMLButtonElement>(".cv-skill-toggle");
    expect([...buttons].map(b => b.textContent?.trim().split(" · ").pop())).toEqual(["outer", "nested", "outer"]);
    expect(document.body.textContent).toContain(pasted);
    buttons[0].click(); await settle();
    expect(document.body.textContent).toContain("archived <img src=x> [REDACTED] end");
    expect(document.querySelector(".cv-skill img")).toBeNull();
    buttons[1].click(); await settle();
    expect(document.body.textContent).not.toContain("last segment");
    await click(".cv-skill .cv-more");
    expect(document.body.textContent).toContain("last segment");
    expect(document.body.textContent).not.toContain("third call");
    const times = [];
    for (let i = 0; i < 20; i++) {
      buttons[0].click(); await nextTick();
      const start = performance.now();
      buttons[0].click(); await nextTick();
      expect(buttons[0].parentElement!.textContent).toContain("archived <img src=x>");
      times.push(performance.now() - start);
    }
    const p95 = times.sort((a, b) => a - b)[18];
    console.info(agent, "loaded skill p95 ms", p95);
    expect(p95).toBeLessThanOrEqual(100);
    await click(".cv-close");
    await row().get('button[aria-label="' + i18n.global.t("workRecords.rename") + '"]').trigger("click");
    const rename = row().get("input");
    await rename.setValue("Custom & <new> Bearer fake-secret");
    await rename.trigger("keydown.enter");
    await settle();
    const renamed = "Custom & <new> [REDACTED]";
    expect(row().text()).toContain(renamed);
    await row().trigger("click"); await settle();
    await click(".cv-title-toggle");
    await click(".cv-title-copy");
    expect(copied[1]).toBe(renamed);
    await click(".cv-earlier button");
    const questions = [...document.querySelectorAll(".cv-question")];
    expect(questions.pop()?.textContent).toContain(pasted);
    const first = questions.shift()!;
    expect(first.textContent?.length).toBeLessThan(100000);
    for (let part = 0; part < 4; part++) {
      first.querySelector<HTMLButtonElement>(".cv-more")!.click();
      await settle();
    }
    expect(first.querySelector(".cv-input-text")?.textContent).toBe(large);
    expect(readFileSync(path, "utf8")).toBe(rows.join("\n"));
    await click(".cv-close");
    for (const target of [agent, agent === "claude" ? "codex" : "claude"]) {
      await row().trigger("click"); await settle();
      await click(".cv-foot .ui-button");
      expect(pages).toBeGreaterThan(1);
      expect(markdown).not.toContain("synthetic-token");
      expect(markdown.match(/<details>/g)).toHaveLength(3);
      await click(".cv-close");
      await list.get('[data-testid="import-engine"]').setValue(target);
      await list.get('[data-testid="import-markdown"]').trigger("click");
      await settle();
      const copy = list.get('[data-record-key="' + target + ':' + imported + '"]');
      expect(copy.get('[data-testid^="resume-"]').attributes("disabled")).toBeDefined();
      await copy.trigger("click"); await settle();
      expect(document.body.textContent).toContain(pasted);
      expect(document.querySelectorAll(".cv-skill-toggle")).toHaveLength(3);
      await click(".cv-skill-toggle");
      expect(document.body.textContent).toContain("archived <img src=x> [REDACTED] end");
      await click(".cv-close");
    }
    const standalone = list.findAll(".unfiled-row").find(el => el.text().includes("archived-only"))!;
    await standalone.trigger("click"); await settle();
    expect(document.querySelector("h1")?.textContent).toBe("archived-only");
    expect(document.querySelector(".cv-question")).toBeNull();
    await click(".cv-skill-toggle");
    expect(document.body.textContent).toContain("standalone");
    if (agent === "codex") {
      expect(questions).toHaveLength(1);
      expect(questions[0].textContent).toContain(i18n.global.t("history.viewer.original"));
      expect(questions[0].querySelector(".cv-input-text")?.textContent).toBe(expected);
      expect([...questions[0].querySelectorAll("img, .cv-input-text")].map(el => el.tagName)).toEqual(["IMG", "DIV"]);
      return;
    }
    expect(questions).toHaveLength(3);
    expect(questions[0].textContent).toContain("/demo one\n  中文");
    expect(questions[1].textContent).toMatch(/before\s*a\.pdf \[REDACTED\]\s*after/);
    expect(questions[1].textContent).not.toContain("synthetic-token");
    expect(questions[2].textContent).toContain("remaining");
    for (const [i, status] of ["reconstructed", "original", "missing"].entries()) {
      expect(questions[i].textContent).toContain(i18n.global.t("history.viewer." + status));
    }
  } finally {
    list?.unmount();
    viewer?.unmount();
    clearMocks();
    await cli?.stop();
    rmSync(temp, { recursive: true, force: true });
  }
}, 45000);

it("cancels pending reads by request id and reuses all 1000 cached summaries", async () => {
  const pinia = createPinia();
  setActivePinia(pinia);
  const explorer = useWorkspaceExplorerStore();
  explorer.workspace = "/isolated";
  const pending = new Map<string, (value: unknown) => void>();
  const cancelled: string[] = [];
  let lists = 0;
  mockIPC((cmd, payload) => {
    const args = payload as Record<string, string>;
    if (cmd === "conversation_list") {
      lists++;
      return { conversations: Array.from({ length: 1000 }, (_, i) => ({
        agent: "claude", title: "question-" + i, conversation_id: String(i),
      })) };
    }
    if (cmd === "conversation_read") {
      return new Promise(resolve => pending.set(args.requestId, resolve));
    }
    if (cmd === "conversation_cancel") {
      cancelled.push(args.requestId);
      pending.get(args.requestId)!({ messages: [] });
      pending.delete(args.requestId);
      return;
    }
    throw new Error(cmd);
  });
  const viewer = mount(ConversationViewer, { attachTo: document.body, global: { plugins: [pinia, i18n] } });
  try {
    await explorer.loadConversations();
    explorer.openConversationViewer("claude", "0", "first");
    await flushPromises();
    const cached = [], switched = [];
    for (let i = 1; i <= 20; i++) {
      const before = performance.now();
      await explorer.loadConversations();
      expect(explorer.conversations[999].title).toBe("question-999");
      cached.push(performance.now() - before);
      const previous = [...pending.keys()];
      expect(previous).toHaveLength(1);
      const start = performance.now();
      explorer.openConversationViewer("claude", String(i), "switch-" + i);
      await nextTick();
      await flushPromises();
      expect(cancelled[cancelled.length - 1]).toBe(previous[0]);
      switched.push(performance.now() - start);
    }
    expect(lists).toBe(1);
    const p95 = (values: number[]) => values.sort((a, b) => a - b)[18];
    console.info("H16 cached list and cancel IPC p95 ms", p95(cached), p95(switched));
    expect(p95(cached)).toBeLessThanOrEqual(100);
    expect(p95(switched)).toBeLessThanOrEqual(300);
  } finally {
    viewer.unmount();
    await flushPromises();
    clearMocks();
  }
});
