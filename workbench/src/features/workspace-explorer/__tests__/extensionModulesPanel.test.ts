import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import ExtensionModulesPanel from "../ExtensionModulesPanel.vue";
import { i18n } from "../../../i18n";
const ipc = vi.hoisted(() => ({ loadExtensionModules: vi.fn(), saveExtensionModules: vi.fn(), extensionsCall: vi.fn() }));
const extensions = vi.hoisted(() => ({ canLoad: false, marketSkills: [], marketMcp: [], marketPlugins: [], errorsByKind: {},
  searchSkills: vi.fn(), searchMcp: vi.fn(), searchPlugins: vi.fn() }));
vi.mock("../../../lib/ipc", () => ipc);
vi.mock("../../../stores/extensions", () => ({ useExtensionsStore: () => extensions }));
beforeEach(() => {
  vi.clearAllMocks(); i18n.global.locale.value = "zh-CN";
  ipc.loadExtensionModules.mockResolvedValue({ schema_version: 1, revision: 0, definitions: [], hidden_builtin_ids: [] });
  ipc.saveExtensionModules.mockImplementation(async (_revision, document) => JSON.parse(JSON.stringify({ ...document, revision: 1 })));
});
const render = () => mount(ExtensionModulesPanel, { global: { plugins: [createPinia(), i18n] } });
afterEach(() => vi.restoreAllMocks());
describe("module editor", () => {
  it("saves the installable source directories when research recommendations are selected", async () => {
    const wrapper = render(); await flushPromises();
    await wrapper.get('[data-testid="module-new"]').trigger("click");
    await wrapper.get('[data-testid="module-name"]').setValue("Research source paths");
    for (const name of ["literature-search-arxiv", "literature-search-openalex", "pubmed-database", "literature-search-europepmc"]) {
      const choice = wrapper.findAll(".module-candidates button").find(button => button.text().startsWith(name));
      expect(choice).toBeDefined();
      await choice!.trigger("click");
    }
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(ipc.saveExtensionModules.mock.calls[0]?.[1].definitions[0].members).toEqual([
      { kind: "skills", identity: "google-deepmind/science-skills:literature_search_arxiv", name: "literature-search-arxiv", source_url: "https://github.com/google-deepmind/science-skills" },
      { kind: "skills", identity: "google-deepmind/science-skills:literature_search_openalex", name: "literature-search-openalex", source_url: "https://github.com/google-deepmind/science-skills" },
      { kind: "skills", identity: "google-deepmind/science-skills:pubmed_database", name: "pubmed-database", source_url: "https://github.com/google-deepmind/science-skills" },
      { kind: "skills", identity: "google-deepmind/science-skills:literature_search_europepmc", name: "literature-search-europepmc", source_url: "https://github.com/google-deepmind/science-skills" },
    ]);
    expect(ipc.extensionsCall).not.toHaveBeenCalled(); wrapper.unmount();
  });
  it("creates an offline mixed module, prevents duplicates, removes a member, and saves without installation", async () => {
    const wrapper = render(); await flushPromises();
    await wrapper.get('[data-testid="module-new"]').trigger("click");
    await wrapper.get('[data-testid="module-name"]').setValue("QA mixed");
    for (const kind of ["skills", "mcp", "plugins"]) {
      await wrapper.get("select").setValue(kind);
      const choice = wrapper.get(".module-candidates button");
      await choice.trigger("click");
      expect(choice.attributes("disabled")).toBeDefined();
    }
    expect(wrapper.findAll(".module-members li")).toHaveLength(3);
    await wrapper.get(".module-members button").trigger("click");
    expect(wrapper.findAll(".module-members li")).toHaveLength(2);
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(ipc.saveExtensionModules.mock.calls[0]?.[1].definitions[0].members.map((m: any) => m.kind)).toEqual(["mcp", "plugins"]);
    expect(wrapper.find('[data-testid="module-editor"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("QA mixed");
    expect(ipc.extensionsCall).not.toHaveBeenCalled(); wrapper.unmount();
  });
  it("reveals a save conflict, retains the draft and only retries after the user reloads", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const wrapper = render(); await flushPromises();
    await wrapper.get('[data-testid="module-new"]').trigger("click");
    await wrapper.get('[data-testid="module-name"]').setValue("Keep my draft");
    ipc.saveExtensionModules.mockRejectedValueOnce({ technical_detail: "revision conflict" });
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect((wrapper.get('[data-testid="module-name"]').element as HTMLInputElement).value).toBe("Keep my draft");
    const alert = wrapper.get('[role="alert"]');
    expect(alert.text()).toBe("revision conflict");
    expect(scroll.mock.contexts).toEqual([alert.element]);
    expect(scroll).toHaveBeenCalledWith({ block: "nearest", inline: "nearest" });
    expect(ipc.saveExtensionModules).toHaveBeenCalledTimes(1);
    ipc.loadExtensionModules.mockResolvedValueOnce({ schema_version: 1, revision: 8, definitions: [], hidden_builtin_ids: [] });
    await wrapper.findAll("button").find(button => button.text() === "重新读取定义")!.trigger("click");
    await flushPromises();
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect((wrapper.get('[data-testid="module-name"]').element as HTMLInputElement).value).toBe("Keep my draft");
    expect(ipc.saveExtensionModules).toHaveBeenCalledTimes(1);
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(ipc.saveExtensionModules.mock.calls[1]?.[0]).toBe(8);
    expect(wrapper.find('[data-testid="module-editor"]').exists()).toBe(false);
    expect(scroll).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });
  it("reveals the name validation on every rejected submit without saving or losing the draft", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const wrapper = render(); await flushPromises();
    await wrapper.get('[data-testid="module-new"]').trigger("click");
    await wrapper.get('[data-testid="module-name"]').setValue("   ");
    await wrapper.get(".module-candidates button").trigger("click");
    for (let attempt = 0; attempt < 2; attempt++) {
      await wrapper.get("form").trigger("submit"); await flushPromises();
      expect(scroll.mock.contexts[attempt]).toBe(wrapper.get('[role="alert"]').element);
    }
    expect(scroll).toHaveBeenCalledTimes(2);
    expect(ipc.saveExtensionModules).not.toHaveBeenCalled();
    expect(wrapper.findAll(".module-members li")).toHaveLength(1);
    wrapper.unmount();
  });
  it("deletes a built-in module and reinstalls it from the offline definition", async () => {
    const wrapper = render(); await flushPromises();
    const research = () => wrapper.findAll("article.module-card").find(card => card.text().includes("科研基础"));
    expect(research()).toBeDefined();
    await research()!.findAll("button").find(button => button.text() === "删除定义")!.trigger("click");
    await research()!.findAll("button").find(button => button.text() === "确认移除")!.trigger("click");
    await flushPromises();
    expect(research()).toBeUndefined();
    await wrapper.get('[data-testid="module-available"]').findAll("button")[0]!.trigger("click");
    await flushPromises();
    expect(research()).toBeDefined();
    expect(wrapper.find('[data-testid="module-available"]').exists()).toBe(false);
    wrapper.unmount();
  });
  it("removes one built-in member without deleting the module", async () => {
    const wrapper = render(); await flushPromises();
    const research = () => wrapper.findAll("article.module-card").find(card => card.text().includes("科研基础"));
    await research()!.findAll("button").find(button => button.text() === "查看／编辑")!.trigger("click");
    await flushPromises();
    expect(wrapper.findAll(".module-members li")).toHaveLength(2);
    await wrapper.findAll(".module-members button")[0]!.trigger("click");
    expect(wrapper.findAll(".module-members li")).toHaveLength(1);
    await wrapper.get('[data-testid="module-editor"]').trigger("submit");
    await flushPromises();
    expect(wrapper.find('[data-testid="module-editor"]').exists()).toBe(false);
    expect(research()!.text()).toContain("1 个成员");
    expect(ipc.saveExtensionModules).toHaveBeenCalledTimes(1);
    const saved = ipc.saveExtensionModules.mock.calls[0]![1];
    expect(saved.definitions.find((m: any) => m.id === "aisc-research-basics-v1").members).toHaveLength(1);
    wrapper.unmount();
  });
});
