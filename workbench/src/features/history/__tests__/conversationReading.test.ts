import { describe, expect, it } from "vitest";
import { readingTurns, recordLink } from "../conversationReading";
import { renderRecordMarkdown } from "../recordMarkdown";
import type { ConversationReadMessage } from "../../../types";

function msg(ordinal: number, kind: ConversationReadMessage["kind"], text: string, role: ConversationReadMessage["role"] = "assistant", phase?: string): ConversationReadMessage {
  return { ordinal, kind, text, role, phase };
}

describe("record reading", () => {
  it("collects all execution and commentary in one fold per turn without hiding the answer", () => {
    const turns = readingTurns([
      msg(0, "message", "问题", "user"), msg(1, "reasoning", "想法"),
      msg(2, "message", "先查文件", "assistant", "commentary"), msg(3, "tool_use", "ls"),
      msg(4, "message", "回答一"), msg(5, "tool_use", "test"), msg(6, "message", "最终回答"),
      msg(7, "message", "下一个问题", "user"), msg(8, "message", "第二个答案"),
    ]);
    expect(turns).toHaveLength(2);
    expect(turns[0].activity.map(m => m.ordinal)).toEqual([1, 2, 3, 4, 5]);
    expect(turns[0].answers.map(m => m.text)).toEqual(["最终回答"]);
    expect(turns[1].activity).toHaveLength(0);
  });
  it("maps container/host/file URLs while rejecting unsafe schemes and traversal", () => {
    expect(recordLink("/root/app/docs/a.md:12", "C:\\project")).toEqual({ kind: "file", path: "docs/a.md" });
    expect(recordLink("file:///C:/project/a%20b.pdf", "C:\\project")).toEqual({ kind: "file", path: "a b.pdf" });
    expect(recordLink("https://example.com", "/ws")?.kind).toBe("web");
    // D-21: bare filenames and absolute workspace paths stay clickable.
    expect(recordLink("report.md", "/ws")).toEqual({ kind: "file", path: "report.md" });
    expect(recordLink("/ws/out/report.md", "/ws")).toEqual({ kind: "file", path: "out/report.md" });
    expect(recordLink("C:\\ws\\out\\report.md", "C:\\ws")).toEqual({ kind: "file", path: "out/report.md" });
    // A literal '%' is a filename character, not a broken escape.
    expect(recordLink("100%.md", "/ws")).toEqual({ kind: "file", path: "100%.md" });
    for (const value of ["javascript:alert(1)", "../private", "/etc/passwd", "//evil/a", "file://server/share/a", "%2e%2e/secret"]) {
      expect(recordLink(value, "/ws")).toBeNull();
    }
  });
  it("keeps the slash command verbatim and folds its argument into execution", () => {
    const turns = readingTurns([
      msg(0, "command", "/office-hours", "user"),
      msg(1, "prompt", "核对数据", "user"),
      { ordinal: 2, role: "user", kind: "skill", name: "office-hours", text: "Base directory for this skill: /root/skills/office-hours" },
      msg(3, "reasoning", "按技能核对", "assistant"),
      msg(4, "message", "核对完成", "assistant"),
      msg(5, "command", "/compact", "user"),
      { ordinal: 6, role: "assistant", kind: "compact", text: "This session is being continued from a previous conversation." },
      msg(7, "message", "继续", "user"),
    ]);
    expect(turns).toHaveLength(3);
    // D-13: the question is the original slash command; the argument and the
    // injected skill body are execution, never the user's question.
    expect(turns[0].questions.map(m => m.text)).toEqual(["/office-hours"]);
    expect(turns[0].activity.map(m => m.kind)).toEqual(["prompt", "skill", "reasoning"]);
    expect(turns[0].activity.map(m => m.text)).toContain("核对数据");
    expect(turns[0].answers.map(m => m.text)).toEqual(["核对完成"]);
    // /compact directive and its reply are split, never merged into one user turn.
    expect(turns[1].questions.map(m => m.text)).toEqual(["/compact"]);
    expect(turns[1].activity).toHaveLength(0);
    expect(turns[1].answers.map(m => m.text)).toEqual(["This session is being continued from a previous conversation."]);
    expect(turns[2].questions.map(m => m.text)).toEqual(["继续"]);
  });
  it("renders GFM, math, code and footnotes while rejecting executable markup", () => {
    const html = renderRecordMarkdown("# 标题\n\n|a|b|\n|-|-|\n|1|2|\n\n- [x] 完成\n\n$x^2$\n\n```js\nconst x = 1;\n```\n\n脚注[^1]\n\n[^1]: 内容\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))");
    expect(html).toContain("<h1"); expect(html).toContain("<table");
    expect(html).toContain('type="checkbox"'); expect(html).toContain("katex");
    expect(html).toContain("hljs"); expect(html).toContain("footnote");
    expect(html).not.toContain("<script>"); expect(html).not.toContain('href="javascript:');
  });
});
