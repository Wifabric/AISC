/**
 * b25 fold parity (T6 option C): code blocks in the Work Records preview (and
 * therefore in the terminal MD view, which mounts the same RecordContent) get
 * a clickable header that collapses/expands the code body. The rest of the
 * preview HTML is unchanged.
 */
import { afterEach, describe, expect, it } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import RecordContent from "../RecordContent.vue";

const CODE = ["## Plan", "", "```ts", "const x = 1;", "```", ""].join("\n");

let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  document.body.innerHTML = "";
});

async function mountContent(text: string) {
  const pinia = createPinia();
  setActivePinia(pinia);
  wrapper = mount(RecordContent, {
    attachTo: document.body,
    props: { text, workspace: "/ws" },
    global: { plugins: [pinia, i18n] },
  });
  await flushPromises();
  return wrapper;
}

describe("RecordContent code-block folding (b25 C)", () => {
  it("gives a code block a foldable header that toggles the body", async () => {
    const view = await mountContent(CODE);
    const header = view.get("button.record-code-fold");
    expect(header.text()).toContain("ts");
    expect(header.attributes("aria-expanded")).toBe("true");

    const block = view.get(".record-code-block");
    expect(block.classes()).not.toContain("record-code-folded");
    expect(block.get("pre code").text()).toContain("const x = 1;");

    await header.trigger("click");
    expect(block.classes()).toContain("record-code-folded");
    expect(header.attributes("aria-expanded")).toBe("false");
    expect(header.text()).toContain("ts");

    await header.trigger("click");
    expect(block.classes()).not.toContain("record-code-folded");
    expect(header.attributes("aria-expanded")).toBe("true");
  });

  it("keeps the code-copy control working alongside the fold header", async () => {
    const view = await mountContent(CODE);
    expect(view.find("button.record-code-fold").exists()).toBe(true);
    expect(view.find("pre button.record-code-copy").exists()).toBe(true);
  });

  it("labels a block without a language as code", async () => {
    const view = await mountContent("```\nplain\n```");
    expect(view.get("button.record-code-fold").text()).toContain("code");
  });
});
