import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { clearMocks, mockIPC } from "@tauri-apps/api/mocks";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { expect, it } from "vitest";
import { i18n } from "../../../i18n";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import ConversationViewer from "../ConversationViewer.vue";

it.each(["claude", "codex"] as const)("shows the same %s input in the CLI list and the Workbench reader", async agent => {
  const temp = mkdtempSync(join(tmpdir(), "aisc-history-"));
  let viewer: VueWrapper | undefined;
  try {
    const workspace = join(temp, "workspace");
    const data = join(temp, "data");
    mkdirSync(workspace);
    mkdirSync(data);
    const root = resolve(process.cwd(), "..");
    const python = (...args: string[]) => execFileSync(process.platform === "win32" ? "python" : "python3", args, {
      cwd: root, encoding: "utf8", timeout: 15000,
      env: { ...process.env, AISC_DATA_ROOT: data, PYTHONPATH: join(root, "src"), PYTHONUTF8: "1" },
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
      [{ type: "text", text: "before" }, { type: "document", filename: "a.pdf", url: "a.pdf" },
        { type: "text", text: "after" }],
      "<command-args>remaining</command-args>",
    ].map(content => JSON.stringify({ type: "user", message: { role: "user", content } }));
    writeFileSync(path, rows.join("\n"));
    // Substitute only the native shell. The Pinia actions and IPC wrappers
    // invoke real source CLI commands against the same redirected data root.
    mockIPC((cmd, payload) => {
      const args = payload as Record<string, string>;
      const cli = ["-m", "aisc", "conversation", cmd === "conversation_list" ? "list" : "read",
        "--workspace", args.workspace, "--format", "json"];
      if (cmd === "conversation_read") {
        cli.push("--agent", args.agent, "--conversation-id", args.conversationId, "--tail", String(args.tail));
      } else if (cmd !== "conversation_list") throw new Error(cmd);
      return JSON.parse(python(...cli)).data;
    });
    const pinia = createPinia();
    setActivePinia(pinia);
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = workspace;
    await explorer.loadConversations();
    expect(explorer.conversationsError).toBeNull();
    const [item] = explorer.conversations;
    const expected = agent === "claude" ? "/demo one\n  中文" : "[$demo](/sample/SKILL.md)\n  test";
    expect(item.title).toBe(expected);
    explorer.openConversationViewer(agent, item.conversation_id, item.title);
    viewer = mount(ConversationViewer, { attachTo: document.body, global: { plugins: [pinia, i18n] } });
    await flushPromises();
    const questions = [...document.querySelectorAll(".cv-question")];
    expect(readFileSync(path, "utf8")).toBe(rows.join("\n"));
    if (agent === "codex") {
      expect(questions).toHaveLength(1);
      expect(questions[0].textContent).toContain(i18n.global.t("history.viewer.original"));
      expect(questions[0].querySelector(".cv-input-text")?.textContent).toBe(expected);
      expect([...questions[0].querySelectorAll("img, .cv-input-text")].map(el => el.tagName)).toEqual(["IMG", "DIV"]);
      return;
    }
    expect(questions).toHaveLength(3);
    expect(questions[0].textContent).toContain("/demo one\n  中文");
    expect(questions[1].textContent).toMatch(/before\s*a\.pdf\s*after/);
    expect(questions[2].textContent).toContain("remaining");
    for (const [i, status] of ["reconstructed", "original", "missing"].entries()) {
      expect(questions[i].textContent).toContain(i18n.global.t("history.viewer." + status));
    }
  } finally {
    viewer?.unmount();
    clearMocks();
    rmSync(temp, { recursive: true, force: true });
  }
}, 45000);
