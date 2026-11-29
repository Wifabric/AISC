/**
 * b25 (T6 redo): the terminal Markdown view must render through the SAME
 * preview pipeline as the Work Records reader (recordMarkdown.ts /
 * RecordContent.vue), not the terminal SGR line renderer. These tests pin the
 * user-visible contract: identical HTML, selectable text, and a scroll
 * container that can be sent to the live tail.
 */
import { afterEach, describe, expect, it } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import RecordContent from "../../history/RecordContent.vue";
import { renderRecordMarkdown } from "../../history/recordMarkdown";
import MarkdownOutputView from "../MarkdownOutputView.vue";

/** Rich markdown with no fenced code and no file paths, so the preview adds
 * no post-render affordances and its HTML is exactly the renderer output. */
const RICH = [
  "# 标题",
  "",
  "**粗体** 与 `行内码`",
  "",
  "> 引用",
  "",
  "- 条目一",
  "- 条目二",
  "",
  "| a | b |",
  "|---|---|",
  "| 1 | 2 |",
  "",
  "$x^2$",
  "",
  "脚注[^1]",
  "",
  "[^1]: 内容",
  "",
].join("\n");

/** Fenced code triggers the preview's code-copy control in both views. */
const CODE = [
  "## Plan",
  "",
  "```ts",
  "const x = 1;",
  "```",
  "",
  "- first item",
  "",
].join("\n");

let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  window.getSelection()?.removeAllRanges();
});

function mountView(text: string) {
  const pinia = createPinia();
  setActivePinia(pinia);
  wrapper = mount(MarkdownOutputView, {
    attachTo: document.body,
    props: { text, workspace: "/ws" },
    global: { plugins: [pinia, i18n] },
  });
  return wrapper;
}

function normalize(html: string): string {
  const el = document.createElement("div");
  el.innerHTML = html;
  return el.innerHTML;
}

describe("MarkdownOutputView (b25 preview parity)", () => {
  it("renders the exact recordMarkdown output for the same source", async () => {
    const view = mountView(RICH);
    await flushPromises();
    const body = view.get(".record-markdown").element;
    expect(normalize(body.innerHTML)).toBe(normalize(renderRecordMarkdown(RICH)));
  });

  it("renders the same DOM as the Work Records preview (RecordContent)", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const preview = mount(RecordContent, {
      attachTo: document.body,
      props: { text: CODE, workspace: "/ws" },
      global: { plugins: [pinia, i18n] },
    });
    const view = mount(MarkdownOutputView, {
      attachTo: document.body,
      props: { text: CODE, workspace: "/ws" },
      global: { plugins: [pinia, i18n] },
    });
    await flushPromises();
    expect(normalize(view.get(".record-markdown").element.innerHTML)).toBe(
      normalize(preview.get(".record-markdown").element.innerHTML),
    );
    preview.unmount();
    view.unmount();
  });

  it("keeps MD view text selectable", async () => {
    const view = mountView(RICH);
    await flushPromises();
    // Selecting the rendered text returns it (no selection-blocking ancestor).
    const heading = view.get(".record-markdown h1").element;
    const range = document.createRange();
    range.selectNodeContents(heading);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    expect(selection.toString()).toBe("标题");

    // No ancestor (up to the document) disables user selection inline.
    let node: HTMLElement | null = view.get('[data-testid="markdown-output"]').element as HTMLElement;
    while (node) {
      expect(node.style.userSelect).not.toBe("none");
      node = node.parentElement;
    }
  });

  it("sent the scroll container to the bottom on request", async () => {
    const view = mountView(RICH);
    await flushPromises();
    const root = view.get('[data-testid="markdown-output"]').element as HTMLElement;
    Object.defineProperty(root, "scrollHeight", { value: 321, configurable: true });
    root.scrollTop = 7;
    (view.vm as unknown as { scrollToBottom: () => void }).scrollToBottom();
    expect(root.scrollTop).toBe(321);
  });
});
