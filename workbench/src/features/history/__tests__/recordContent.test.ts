/**
 * b25 fold parity (T6 option C): code blocks in the Work Records preview (and
 * therefore in the terminal MD view, which mounts the same RecordContent) get
 * a clickable header that collapses/expands the code body. The rest of the
 * preview HTML is unchanged.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { openUrl } from "@tauri-apps/plugin-opener";
import type { ConversationAttachment } from "../../../types";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import RecordContent from "../RecordContent.vue";

vi.mock("@tauri-apps/api/core", async importOriginal => ({
  ...await importOriginal<typeof import("@tauri-apps/api/core")>(), invoke: vi.fn(),
}));
vi.mock("@tauri-apps/plugin-opener", () => ({ openUrl: vi.fn() }));

const CODE = ["## Plan", "", "```ts", "const x = 1;", "```", ""].join("\n");

let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  document.body.innerHTML = "";
  vi.resetAllMocks();
});

async function mountContent(text: string, attachments?: ConversationAttachment[]) {
  const pinia = createPinia();
  setActivePinia(pinia);
  wrapper = mount(RecordContent, {
    attachTo: document.body,
    props: { text, attachments, workspace: "/ws" },
    global: { plugins: [pinia, i18n] },
  });
  await flushPromises();
  return wrapper;
}

it("loads embedded images through the host but hands explicit opens to the browser", async () => {
  const url = "https://images.example.org/photo.png";
  const data = "data:image/png;base64,iVBORw0KGgo=";
  let finish!: (value: string) => void;
  const pending = new Promise<string>(resolve => { finish = resolve; });
  vi.mocked(invoke).mockImplementation(async command => command === "workspace_read_image" ? data : pending);
  const view = await mountContent(`![remote](${url}) ![local](pic.png) [link](${url})`, [
    { kind: "image", name: "photo", url: url + "?attachment" },
    { kind: "image", name: "inline", url: data },
  ]);
  expect(view.find("img[src^='http']").exists()).toBe(false);
  expect(invoke).toHaveBeenCalledWith("record_web_image", { url });
  expect(invoke).toHaveBeenCalledWith("record_web_image", { url: url + "?attachment" });
  expect(invoke).toHaveBeenCalledWith("workspace_read_image", { workspace: "/ws", relativePath: "pic.png" });
  expect(view.get("img[alt=local]").attributes("src")).toBe(data);
  expect(view.get("img[alt=inline]").attributes("src")).toBe(data);
  expect(openUrl).not.toHaveBeenCalled();
  finish(data);
  await flushPromises();
  expect(view.get("img[alt=remote]").attributes("src")).toBe(data);
  expect(view.get("img[alt=photo]").attributes("src")).toBe(data);
  await view.get("a").trigger("click");
  expect(openUrl).toHaveBeenCalledWith(url);
  expect(invoke).toHaveBeenCalledTimes(3);
});

it("drops stale images and never retries a refused load as a native URL", async () => {
  const url = "https://images.example.org/item.png";
  vi.mocked(invoke).mockResolvedValueOnce("data:image/png;base64,iVBORw0KGgo=");
  const view = await mountContent(`![remote](${url})`);
  expect(view.get("img").attributes("src")).toMatch(/^data:/);
  vi.mocked(invoke).mockRejectedValue(new Error("private-marker"));
  await view.setProps({ workspace: "/other", attachments: [{ kind: "image", name: "photo", url }] });
  await flushPromises();
  expect(view.find("img[src]").exists()).toBe(false);
  expect(view.text()).toContain(i18n.global.t("history.viewer.imageUnavailable"));
  expect(view.html()).not.toContain("private-marker");
  expect(invoke).toHaveBeenCalledTimes(3);
  expect(openUrl).not.toHaveBeenCalled();
});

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
