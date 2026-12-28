import { afterEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import ConversationViewer from "../ConversationViewer.vue";
import type { ConversationReadResult } from "../../../types";

vi.mock("../../../lib/ipc", () => ({ conversationCancel: vi.fn(async () => {}) }));
vi.mock("@tauri-apps/plugin-opener", () => ({ openUrl: vi.fn() }));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => ({ writeText: vi.fn() }));
let wrapper: VueWrapper | undefined;
afterEach(() => { wrapper?.unmount(); document.body.innerHTML = ""; vi.restoreAllMocks(); });
function page(text: string, start = 0): ConversationReadResult {
  return { schema: "aisc.conversation-read/v1", conversation_id: "id", agent: "codex", file_size: 1,
    total: 5 + start, start, malformed_lines: 0, degraded_reason: null,
    messages: [
      { ordinal: start, role: "user", kind: "message", text: "请说明结果" },
      { ordinal: start + 1, role: "assistant", kind: "reasoning", text: "分析方案" },
      { ordinal: start + 2, role: "assistant", kind: "message", text: "正在检查", phase: "commentary" },
      { ordinal: start + 3, role: "assistant", kind: "tool_use", text: "ls", name: "bash", result: "a.md" },
      { ordinal: start + 4, role: "assistant", kind: "message", text },
    ] };
}
function setup() {
  const pinia = createPinia(); setActivePinia(pinia);
  const explorer = useWorkspaceExplorerStore(); explorer.workspace = "/ws";
  const read = vi.spyOn(explorer, "readConversationPage");
  explorer.openConversationViewer("codex", "id", "记录阅读");
  return { pinia, explorer, read };
}
function show(pinia: ReturnType<typeof createPinia>) {
  wrapper = mount(ConversationViewer, { attachTo: document.body, global: { plugins: [pinia, i18n] } });
}
describe("Work Record reader", () => {
  it.each(["segment", "previous"])("retries the failed %s cursor without resetting the view", async kind => {
    const { pinia, read } = setup();
    const data = { ...page("retained"), revision: "v1", earlier: "older" };
    data.messages[0].next_segment = "continuation";
    const cursor = kind === "segment" ? "continuation" : "older";
    read.mockResolvedValueOnce(data).mockRejectedValueOnce(new Error("retry-me"))
      .mockResolvedValueOnce({ ...page("done"), revision: "v1",
        messages: [{ ordinal: kind === "segment" ? 0 : -1, role: "user", kind: "message", text: "done" }] });
    show(pinia); await flushPromises();
    document.querySelector<HTMLButtonElement>(kind === "segment" ? ".cv-question .cv-more" : ".cv-earlier button")!.click();
    await flushPromises();
    document.querySelector<HTMLButtonElement>(".cv-note[role=alert] button")!.click();
    await flushPromises();
    expect(read.mock.calls.map(call => call[4]?.cursor)).toEqual(["latest", cursor, cursor]);
    expect(document.body.textContent).toContain("retained");
    expect(document.body.textContent).toContain("done");
  });

  it("keeps each historical skill with its recorded owner even after another question", async () => {
    const { pinia, read } = setup();
    const data = page("final");
    const input = { originalText: null, command: null, arguments: null, reconstruction: "missing" as const,
      source: "codex.skill", skills: [] };
    const pasted = "<skill><name>manual</name></skill>\n# AGENTS.md";
    const body = "<img src=x> [sample](file:///ws/current/SKILL.md)";
    data.messages = [
      { ordinal: 0, role: "user", kind: "message", text: "first",
        input: { ...input, source: "codex.user_message", originalText: "first", reconstruction: "original",
          skills: [{ name: "demo", ordinal: 1 }, { name: "demo", ordinal: 3 }] } },
      { ordinal: 1, role: "user", kind: "skill", input, name: "demo", text: body },
      { ordinal: 2, role: "user", kind: "message", text: pasted,
        input: { ...input, source: "codex.user_message", originalText: pasted, reconstruction: "original" } },
      { ordinal: 3, role: "user", kind: "skill", input, name: "demo", text: "second call" },
      { ordinal: 4, role: "user", kind: "skill", input, name: "unlinked", text: "old" },
    ];
    read.mockResolvedValue(data);
    show(pinia); await flushPromises();
    const questions = document.querySelectorAll(".cv-question");
    expect(questions[1].textContent).toContain(pasted);
    expect(questions[1].querySelector("button")).toBeNull();
    const skills = questions[0].querySelectorAll<HTMLButtonElement>("button");
    expect(skills).toHaveLength(2);
    expect(document.querySelector('[data-turn="4"] button')?.textContent).toContain("unlinked");
    expect(document.body.textContent).not.toContain(body);
    expect(document.body.textContent).not.toContain("second call");
    skills[1].click(); await flushPromises();
    expect(questions[0].textContent).toContain("second call");
    expect(questions[0].textContent).not.toContain(body);
    skills[0].click(); await flushPromises();
    expect(questions[0].textContent).toContain(body);
    expect(questions[0].querySelector("a, img")).toBeNull();
    skills[1].click(); await flushPromises();
    expect(questions[0].textContent).not.toContain("second call");
    expect(questions[0].textContent).toContain(body);
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("keeps an unchanged full title open across refreshes and rejects a stale segment", async () => {
    const { pinia, explorer, read } = setup();
    const item = { agent: "codex" as const, title: "summary", conversation_id: "id", revision: "a",
      file_size: 30, started_at: null, last_at: null, message_count: 1, resumable: true };
    explorer.conversations = [item];
    const refresh = vi.spyOn(explorer, "loadConversations").mockResolvedValue();
    read.mockResolvedValueOnce({ ...page("answer"), revision: "a" })
      .mockResolvedValueOnce({ ...page("ignored"), revision: "a",
        messages: [{ ordinal: 0, kind: "message", role: "user", text: "partial", next_segment: "next" }] })
      .mockResolvedValueOnce({ ...page("old"), revision: "b" })
      .mockResolvedValueOnce({ ...page("replacement"), revision: "b" });
    show(pinia); await flushPromises();
    const toggle = () => document.querySelector<HTMLButtonElement>(".cv-title-toggle")!.click();
    toggle(); await flushPromises();
    explorer.conversations = [{ ...item }]; await flushPromises();
    expect(document.querySelector(".cv-full-title")?.textContent).toBe("summary");
    explorer.conversations = [{ ...item, title_cursor: "first" }]; await flushPromises();
    toggle(); await flushPromises();
    expect(document.querySelector(".cv-title-copy")).toBeNull();
    expect(document.body.textContent).not.toContain("partial");
    expect(document.body.textContent).toContain("replacement");
    expect(refresh).toHaveBeenCalled();
  });

  it("warns on a peer without input restoration and keeps its text readable", async () => {
    const { pinia, read } = setup();
    read.mockResolvedValue({ ...page("legacy answer"), input_degraded: true });
    show(pinia); await flushPromises();
    expect(document.querySelector(".cv-question")?.textContent).toContain("请说明结果");
    expect(document.querySelector(".cv-limit")?.textContent).toContain(i18n.global.t("history.viewer.legacy"));
  });

  it("marks a peer with input support but no paging and keeps its old text", async () => {
    const { pinia, read } = setup();
    read.mockResolvedValue({ ...page("legacy answer"), paging_degraded: true });
    show(pinia); await flushPromises();
    expect(document.querySelector(".cv-answer")?.textContent).toContain("legacy answer");
    expect(document.querySelector(".cv-limit")?.textContent).toContain(i18n.global.t("history.viewer.legacyPaging"));
  });

  it("replaces the entire view after the file changes during a page request", async () => {
    const { pinia, explorer, read } = setup();
    vi.spyOn(explorer, "loadConversations").mockResolvedValue();
    read.mockResolvedValueOnce({ ...page("old answer"), revision: "a", earlier: "previous" })
      .mockResolvedValueOnce({ ...page("stale"), revision: "b", stale: true })
      .mockResolvedValueOnce({ ...page("replacement"), revision: "b" });
    show(pinia); await flushPromises();
    document.querySelector<HTMLButtonElement>(".cv-earlier button")!.click();
    await flushPromises();
    expect(document.querySelector(".cv-answer")?.textContent).toContain("replacement");
    expect(document.querySelector(".cv-body")?.textContent).not.toMatch(/stale|old answer/);
    expect(explorer.loadConversations).toHaveBeenCalled();
  });

  it("renders structured command arguments and output from the same Codex step", async () => {
    const { pinia, read } = setup();
    const data = page("final");
    const tool = data.messages.find(m => m.kind === "tool_use")!;
    tool.name = "exec";
    tool.text = 'text(await tools.exec_command({cmd:"head -n 1 qa.txt",workdir:"/root/app"}))';
    tool.result = "预览测试：蓝色雨伞 7391";
    read.mockResolvedValue(data);
    show(pinia); await flushPromises();
    const activity = document.querySelector(".cv-activity")!;
    (activity as HTMLDetailsElement).open = true;
    activity.dispatchEvent(new Event("toggle"));
    await flushPromises();
    const button = Array.from(activity.querySelectorAll("summary")).find(e => e.textContent?.includes("exec"))!;
    const detail = button.closest("details")!;
    detail.open = true;
    detail.dispatchEvent(new Event("toggle")); await flushPromises();
    expect(activity.textContent).toContain("head -n 1 qa.txt");
    expect(activity.textContent).toContain("/root/app");
    expect(activity.textContent).toContain("蓝色雨伞 7391");
    expect(activity.textContent).not.toContain("text(await");
  });

  it("only links existing bare workspace paths and exports through the active record", async () => {
    const { pinia, explorer, read } = setup();
    read.mockResolvedValue(page("Files: `src/known file.md` and `src/missing.md`"));
    vi.spyOn(explorer, "missingRecordPaths").mockResolvedValue(new Set(["src/missing.md"]));
    const save = vi.spyOn(explorer, "exportConversation").mockResolvedValue(null);
    show(pinia); await flushPromises();
    expect([...document.querySelectorAll(".cv-answer a")].map(a => a.textContent)).toEqual(["src/known file.md"]);
    (document.querySelector(".cv-foot button") as HTMLButtonElement).click();
    await flushPromises();
    expect(save).toHaveBeenCalledWith("codex", "id", "记录阅读");
    expect(document.querySelector(".cv-answer")?.textContent).toContain("src/missing.md");
  });
  it("renders bare filenames and absolute workspace paths as clickable links (D-21)", async () => {
    const { pinia, explorer, read } = setup();
    read.mockResolvedValue(page("see report.pdf and /ws/out/notes.md"));
    vi.spyOn(explorer, "missingRecordPaths").mockResolvedValue(new Set());
    const open = vi.spyOn(explorer, "openRecordLink").mockResolvedValue();
    show(pinia); await flushPromises();
    const anchors = [...document.querySelectorAll(".cv-answer a")] as HTMLAnchorElement[];
    expect(anchors.map(a => a.textContent)).toEqual(["report.pdf", "/ws/out/notes.md"]);
    anchors[0].click(); await flushPromises();
    expect(open).toHaveBeenCalledWith("report.pdf", "/ws");
    anchors[1].click(); await flushPromises();
    expect(open).toHaveBeenCalledWith("/ws/out/notes.md", "/ws");
  });
  it("shows one collapsed activity item and a fully rendered answer, with no input or live stream", async () => {
    const { pinia, read } = setup(); read.mockResolvedValue(page("## 阅读结果\n\n**完整答案**\n\n$E=mc^2$"));
    show(pinia); await flushPromises();
    expect(document.querySelectorAll(".cv-activity")).toHaveLength(1);
    expect(document.querySelector(".cv-activity")?.hasAttribute("open")).toBe(false);
    expect(document.querySelector(".cv-answer h2")?.textContent).toBe("阅读结果");
    expect(document.querySelector(".cv-answer .katex")).not.toBeNull();
    expect(document.querySelector("textarea, .xterm, [contenteditable=true]")).toBeNull();
    expect(read).toHaveBeenCalledTimes(1);
  });
  it("discards an old response when another conversation is opened", async () => {
    const { pinia, explorer, read } = setup();
    let resolve!: (r: ConversationReadResult) => void;
    read.mockReturnValueOnce(new Promise(r => { resolve = r; })).mockResolvedValueOnce(page("新会话答案"));
    show(pinia); await flushPromises();
    explorer.openConversationViewer("claude", "other", "新记录"); await flushPromises();
    expect(read.mock.calls[0][4]?.signal?.aborted).toBe(true);
    resolve(page("陈旧答案")); await flushPromises();
    expect(document.querySelector(".cv-answer")?.textContent).toContain("新会话答案");
    expect(document.querySelector(".cv-answer")?.textContent).not.toContain("陈旧答案");
  });
  it("closes on workspace switch and ignores outstanding reads", async () => {
    const { pinia, explorer, read } = setup();
    let resolve!: (r: ConversationReadResult) => void;
    read.mockReturnValue(new Promise(r => { resolve = r; })); show(pinia); await flushPromises();
    explorer.workspace = "/other"; await flushPromises(); resolve(page("旧工作区")); await flushPromises();
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  });
  it("loads earlier pages using the exclusive ordinal and groups across the boundary", async () => {
    const { pinia, read } = setup(); read.mockResolvedValueOnce(page("较新答案", 100)).mockResolvedValueOnce(page("较早答案"));
    show(pinia); await flushPromises();
    (document.querySelector(".cv-earlier button") as HTMLButtonElement).click(); await flushPromises();
    expect(read).toHaveBeenLastCalledWith("id", "codex", 100, 100, expect.any(Object));
    expect(document.querySelectorAll(".cv-turn")).toHaveLength(2);
    expect(document.querySelector(".cv-body")?.textContent).toContain("较早答案");
  });
  it("opens contained file links through the store and restores opener focus on Escape", async () => {
    const opener = document.createElement("button"); document.body.append(opener); opener.focus();
    const { pinia, explorer, read } = setup(); read.mockResolvedValue(page("[结果](file:///ws/a.md)"));
    const open = vi.spyOn(explorer, "openRecordLink").mockResolvedValue();
    show(pinia); await flushPromises();
    (document.querySelector(".cv-answer a") as HTMLAnchorElement).click(); await flushPromises();
    expect(open).toHaveBeenCalledWith("file:///ws/a.md", "/ws");
    document.querySelector('[role="dialog"]')?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await flushPromises(); expect(document.activeElement).toBe(opener);
  });
  it("removes a dead link on click without reporting an unavailable-file error", async () => {
    const { pinia, explorer, read } = setup();
    read.mockResolvedValue(page("[失效链接](file:///ws/gone.md)"));
    vi.spyOn(explorer, "missingRecordPaths").mockResolvedValue(new Set());
    vi.spyOn(explorer, "openRecordLink").mockRejectedValue(new Error("gone"));
    show(pinia); await flushPromises();
    const anchor = document.querySelector(".cv-answer a") as HTMLAnchorElement;
    expect(anchor.textContent).toBe("失效链接");
    anchor.click(); await flushPromises();
    expect(document.querySelector(".cv-answer a")).toBeNull();
    expect(document.querySelector(".cv-answer")?.textContent).toContain("失效链接");
    expect(document.querySelector(".record-error")).toBeNull();
  });
  it("splits a /compact directive from its summary and folds skill content into activity", async () => {
    const { pinia, read } = setup();
    const data = page("final");
    data.agent = "claude";
    data.messages = [
      { ordinal: 0, role: "user", kind: "command", name: "/office-hours", text: "/office-hours" },
      { ordinal: 1, role: "user", kind: "prompt", text: "核对数据" },
      { ordinal: 2, role: "user", kind: "skill", name: "office-hours", text: "Base directory for this skill: /root/skills/office-hours\n\n[unsafe](https://example.com)" },
      { ordinal: 3, role: "assistant", kind: "message", text: "核对完成" },
      { ordinal: 4, role: "user", kind: "command", name: "/compact", text: "/compact" },
      { ordinal: 5, role: "assistant", kind: "compact", text: "This session is being continued from a previous conversation." },
    ];
    read.mockResolvedValue(data);
    show(pinia); await flushPromises();
    const skillTurn = document.querySelector('[data-turn="0"]')!;
    expect(skillTurn.querySelector(".cv-question")?.textContent).toContain("/office-hours");
    expect(skillTurn.querySelector(".cv-question")?.textContent).not.toContain("核对数据");
    expect(skillTurn.querySelector(".cv-question")?.textContent).not.toContain("Base directory");
    const activity = skillTurn.querySelector(".cv-activity") as HTMLDetailsElement;
    activity.open = true;
    activity.dispatchEvent(new Event("toggle"));
    await flushPromises();
    expect(skillTurn.querySelector(".cv-activity-list")?.textContent).toContain("核对数据");
    expect(skillTurn.querySelector(".cv-activity-list")?.textContent).toContain("office-hours");
    const skillStep = [...skillTurn.querySelectorAll<HTMLDetailsElement>(".cv-step")]
      .find(step => step.querySelector("summary")?.textContent?.includes("office-hours"))!;
    skillStep.open = true;
    skillStep.dispatchEvent(new Event("toggle"));
    await flushPromises();
    expect(skillStep.textContent).toContain("Base directory");
    expect(skillStep.querySelector("a")).toBeNull();
    const compactTurn = document.querySelector('[data-turn="4"]')!;
    expect(compactTurn.querySelector(".cv-question")?.textContent).toContain("/compact");
    expect(compactTurn.querySelector(".cv-question")?.textContent).not.toContain("This session is being continued");
    expect(compactTurn.querySelector(".cv-answer")?.textContent).toContain("This session is being continued");
  });
});
