/**
 * v2.1.15 b6 Task 6 — Work Records view acceptance behavior.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import componentSource from "../WorkRecordsView.vue?raw";
import { i18n } from "../../../i18n";
import { confirm } from "@tauri-apps/plugin-dialog";
import {
  conversationDelete,
  conversationRename,
  conversationList,
  conversationImport,
  conversationPreflight,
  workRecordAddMember,
  workRecordCreate,
  workRecordDelete,
  workRecordList,
  workRecordReorderCollections,
  workRecordReorderMembers,
  workRecordRename,
  workRecordMoveMember,
  workRecordRemoveMember,
} from "../../../lib/ipc";
import { useWorkspaceExplorerStore } from "../../../stores/workspaceExplorer";
import { useWorkRecordsStore } from "../../../stores/workRecords";
import WorkRecordsView from "../WorkRecordsView.vue";
import type { WorkRecordListResult } from "../../../types";

vi.mock("../../../lib/ipc", () => ({
  conversationList: vi.fn(async () => ({ schema_version: 1, conversations: [] })),
  conversationPreflight: vi.fn(),
  conversationImport: vi.fn(),
  conversationDelete: vi.fn(),
  conversationRename: vi.fn(),
  workspaceList: vi.fn(),
  workspaceOpen: vi.fn(),
  workspaceCreateFile: vi.fn(),
  workspaceCreateDir: vi.fn(),
  workspaceCopyEntry: vi.fn(),
  workspaceRename: vi.fn(),
  workspaceReveal: vi.fn(),
  workspaceCopyPath: vi.fn(),
  workspaceWatchStart: vi.fn(),
  workspaceWatchStop: vi.fn(),
  logUiEvent: vi.fn(),
  artifactList: vi.fn(),
  artifactInspect: vi.fn(),
  artifactRefresh: vi.fn(),
  workRecordList: vi.fn(),
  workRecordCreate: vi.fn(),
  workRecordRename: vi.fn(),
  workRecordArchive: vi.fn(),
  workRecordRestore: vi.fn(),
  workRecordAddMember: vi.fn(),
  workRecordRemoveMember: vi.fn(),
  workRecordDelete: vi.fn(),
  workRecordReconcile: vi.fn(),
  workRecordReorderCollections: vi.fn(),
  workRecordReorderMembers: vi.fn(),
  workRecordReorderUnfiled: vi.fn(),
  workRecordMoveMember: vi.fn(),
}));
const runtimeMock = vi.hoisted(() => ({
  workspace: "/ws",
  prepareConversationResume: vi.fn().mockResolvedValue(undefined),
  tabs: [] as unknown[],
  activeTabId: null as string | null,
  activateTab: vi.fn(),
  createTab: vi.fn(() => ({ id: "tab-1" })),
  closeLiveConversationSessions: vi.fn(async () => {}),
  liveConversationMembers: vi.fn(() => [] as { agent: string; conversation_id: string }[]),
  resolvePendingConversationAssociations: vi.fn(async () => 0),
  createTrackedTab: vi.fn(async () => ({ tabId: "tab-1" })),
  waitForTabSession: vi.fn(),
  removeTab: vi.fn(async () => {}),
  lastCreatedTabId: null as string | null,
}));

vi.mock("../../../stores/runtime", () => ({
  useRuntimeStore: () => runtimeMock,
}));
vi.mock("@tauri-apps/plugin-dialog", () => ({ confirm: vi.fn() }));

const conversationId = "01a04ca9-d3f6-7021-b9e7-50d48d818c65";
const member = {
  member_key: `codex:${conversationId}`,
  agent: "codex" as const,
  conversation_id: conversationId,
  runtime_id: null,
  source: "manual" as const,
  added_at: "2026-01-01T00:00:00Z",
};
const activeCollection = {
  id: "active-1",
  title: "Feature",
  status: "active" as const,
  created_at: "t",
  updated_at: "t",
  archived_at: null,
  members: [member],
};
const archivedCollection = {
  ...activeCollection,
  id: "archived-1",
  title: "Old",
  status: "archived" as const,
  archived_at: "t",
};
const provider = {
  conversation_id: conversationId,
  agent: "codex" as const,
  title: "Provider",
  started_at: null,
  last_at: null,
  message_count: 1,
  file_size: 10,
  resumable: true,
};

function listResult(): WorkRecordListResult {
  return {
    schema_version: "aisc.work-collections/v1",
    active_collection_id: "active-1",
    collections: [activeCollection, archivedCollection],
    unfiled: [provider],
  };
}

beforeEach(() => {
  setActivePinia(createPinia());
  i18n.global.locale.value = "zh-CN";
  vi.clearAllMocks();
  window.localStorage.clear();
  vi.mocked(workRecordList).mockResolvedValue(listResult());
  vi.mocked(conversationList).mockResolvedValue({ schema_version: 1, conversations: [provider] });
  vi.mocked(confirm).mockResolvedValue(true);
  runtimeMock.liveConversationMembers.mockReturnValue([]);
  runtimeMock.waitForTabSession.mockResolvedValue({ tabId: "tab-1" });
});

async function mountView() {
  const explorer = useWorkspaceExplorerStore();
  explorer.workspace = "/ws";
  explorer.conversations = [provider];
  const wrapper = mount(WorkRecordsView, {
    props: { workspace: "/ws" },
    global: { plugins: [i18n] },
  });
  await flushPromises();
  return { wrapper, explorer };
}

describe("WorkRecordsView", () => {
  it("hides resume and fork in the read-only copy menu", async () => {
    const { wrapper, explorer } = await mountView();
    explorer.conversations = [{ ...provider, resumable: false }];
    await flushPromises();
    await wrapper.get('[data-record-key="' + member.member_key + '"]').trigger("contextmenu");
    await flushPromises();
    const menu = document.querySelector('[data-testid="work-record-context-menu"]')!;
    expect(menu.textContent).toContain(i18n.global.t("workRecords.preview"));
    expect(menu.textContent).not.toContain(i18n.global.t("workRecords.resume"));
    expect(menu.textContent).not.toContain(i18n.global.t("workRecords.forkSession"));
    wrapper.unmount();
  });

  it.each(["input_degraded", "paging_degraded"])("prevents history writes on %s reconnect", async flag => {
    const { wrapper, explorer } = await mountView();
    vi.mocked(conversationList).mockResolvedValueOnce({
      schema_version: 1, conversations: [provider], [flag]: true,
    });
    await explorer.loadConversations(true);
    expect(wrapper.get('[data-testid="import-markdown"]').attributes("disabled")).toBeDefined();
    expect(wrapper.get('[data-testid="delete-active-1"]').attributes("disabled")).toBeDefined();
    await explorer.deleteConversation(provider);
    await explorer.renameConversation(provider, "attempt");
    expect(conversationDelete).not.toHaveBeenCalled();
    expect(conversationRename).not.toHaveBeenCalled();
    await explorer.loadConversations(true);
    expect(wrapper.get('[data-testid="import-markdown"]').attributes("disabled")).toBeUndefined();
    wrapper.unmount();
  });

  it("lets the user choose an import engine and reports damaged markers", async () => {
    const { wrapper } = await mountView();
    vi.mocked(conversationImport).mockResolvedValueOnce(null).mockRejectedValueOnce({ code: "AISC_ERR_USAGE" });
    const button = wrapper.get('[data-testid="import-markdown"]');
    await button.trigger("click");
    await flushPromises();
    expect(conversationImport).toHaveBeenCalledWith("/ws", "claude", "");
    await wrapper.get('[data-testid="import-engine"]').setValue("codex");
    await button.trigger("click");
    await flushPromises();
    expect(conversationImport).toHaveBeenCalledWith("/ws", "codex", "");
    expect(wrapper.get('[role="alert"]').text()).toContain("Markdown");
    wrapper.unmount();
  });

  it("keeps old titles readable and clears the warning after a compatible list refresh", async () => {
    const { wrapper, explorer } = await mountView();
    vi.mocked(conversationList).mockResolvedValueOnce({
      schema_version: 1, conversations: [provider], input_degraded: true,
    });
    await explorer.loadConversations(true);
    expect(wrapper.text()).toContain("Provider");
    expect(wrapper.text()).toContain(i18n.global.t("history.viewer.legacy"));
    await explorer.loadConversations(true);
    expect(wrapper.text()).not.toContain(i18n.global.t("history.viewer.legacy"));
    wrapper.unmount();
  });

  it("auto-refreshes on a real-time session push for its workspace (U-1)", async () => {
    const { wrapper } = await mountView();
    const records = useWorkRecordsStore();
    vi.mocked(workRecordList).mockClear();
    records.notifySessionActivity("/other");
    await flushPromises();
    expect(workRecordList).not.toHaveBeenCalled();
    records.notifySessionActivity("/ws");
    await flushPromises();
    await flushPromises();
    expect(workRecordList).toHaveBeenCalled();
    wrapper.unmount();
  });

  it("refreshes a real-time session push without a loading placeholder (D-14)", async () => {
    const { wrapper, explorer } = await mountView();
    let resolve!: (value: Awaited<ReturnType<typeof conversationList>>) => void;
    vi.mocked(conversationList).mockReturnValueOnce(new Promise((r) => { resolve = r; }));
    useWorkRecordsStore().notifySessionActivity("/ws");
    await flushPromises();
    expect(explorer.conversationsLoading).toBe(false);
    expect(wrapper.text()).not.toContain("加载中");
    resolve({ schema_version: 1, conversations: [provider] });
    await flushPromises();
    expect(explorer.conversationsLoading).toBe(false);
    wrapper.unmount();
  });

  it("remembers a collapsed collection across remounts (D-15)", async () => {
    const first = await mountView();
    const card = () => first.wrapper.find("[data-testid=collection][data-id=active-1]");
    expect(card().find(".work-record-members").exists()).toBe(true);
    await first.wrapper.find("[data-testid=collection-toggle-active-1]").trigger("click");
    await flushPromises();
    expect(card().find(".work-record-members").exists()).toBe(false);
    first.wrapper.unmount();
    // A fresh mount reads the persisted state instead of defaulting to open.
    const second = await mountView();
    expect(second.wrapper.find("[data-testid=collection][data-id=active-1] .work-record-members").exists()).toBe(false);
    second.wrapper.unmount();
  });

  it("shows a failed resume inline instead of silently doing nothing", async () => {
    const { wrapper, explorer } = await mountView();
    explorer.resumeErrors[conversationId] = "Docker not ready";
    await wrapper.vm.$nextTick();
    expect(wrapper.find('[role=alert]').text()).toContain("Docker not ready");
  });
  it("hides archived collections by default and shows them with the switch", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.findAll("[data-testid=collection]").map((w) => w.attributes("data-id")))
      .toEqual(["active-1"]);
    await wrapper.find("[data-testid=show-archived]").setValue(true);
    expect(wrapper.findAll("[data-testid=collection]").map((w) => w.attributes("data-id")))
      .toEqual(["active-1", "archived-1"]);
  });

  it("shows unfiled rows without an active badge", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.find("[data-testid=collection][data-id=active-1]").attributes("data-active")).toBeUndefined();
    expect(wrapper.find("[data-testid^='unfiled-']").text()).toContain("Provider");
  });

  it("collapses and expands a whole collection", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).exists()).toBe(true);
    await wrapper.find("[data-testid=collection-toggle-active-1]").trigger("click");
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).exists()).toBe(false);
    await wrapper.find("[data-testid=collection-toggle-active-1]").trigger("click");
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).exists()).toBe(true);
  });

  it("creates a new work record collapsed by default", async () => {
    vi.mocked(workRecordCreate).mockResolvedValue({
      collection: { ...activeCollection, id: "new-record", title: "新工作记录", members: [] },
    });
    const { wrapper } = await mountView();
    await wrapper.find("[data-testid=new-work-record-title]").setValue("新工作记录");
    await wrapper.find("[data-testid=new-work-record-title]").trigger("keydown.enter");
    await flushPromises();
    expect(workRecordCreate).toHaveBeenCalledWith("/ws", "新工作记录");
    const card = wrapper.find("[data-testid=collection][data-id=new-record]");
    expect(card.exists()).toBe(true);
    expect(card.text()).toContain("新工作记录");
    expect(card.find(".work-record-members").exists()).toBe(false);
    await wrapper.find("[data-testid=collection-toggle-new-record]").trigger("click");
    expect(card.find(".work-record-members").exists()).toBe(true);
  });

  it("does not show or auto-select an Activate collection", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.find("[data-testid=collection][data-id=active-1]").attributes("data-active")).toBeUndefined();
    expect(wrapper.text()).not.toContain("当前工作");
    expect(wrapper.findAll("button").some((b) => b.text() === "激活")).toBe(false);
  });

  it("opens the collection context menu and cancels deletion in a top-layer dialog", async () => {
    const { wrapper } = await mountView();
    await wrapper.get(".work-record-head").trigger("contextmenu");
    await flushPromises();
    (document.querySelector("[data-testid=work-record-context-menu] button") as HTMLButtonElement).click();
    await flushPromises();
    const dialog = wrapper.get("dialog[data-testid=quiet-delete-dialog]");
    await dialog.get("[data-testid=quiet-delete-cancel]").trigger("click");
    expect(wrapper.find("dialog").exists()).toBe(false);
    expect(workRecordDelete).not.toHaveBeenCalled();
  });

  it("confirms the deletion in the Workbench dialog", async () => {
    const { wrapper } = await mountView();
    await wrapper.find(`[data-testid=delete-${activeCollection.id}]`).trigger("click");
    await flushPromises();
    expect(confirm).not.toHaveBeenCalled();
    expect(workRecordDelete).not.toHaveBeenCalled();
    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.exists()).toBe(true);
    expect(dialog.text()).toContain("永久删除");
    await dialog.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    expect(workRecordDelete).toHaveBeenCalledWith("/ws", activeCollection.id);
  });

  it("shows member count and permanent-delete wording in the quiet dialog", async () => {
    const { wrapper } = await mountView();
    await wrapper.find(`[data-testid=delete-${activeCollection.id}]`).trigger("click");
    await flushPromises();
    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.text()).toContain("1");
    expect(dialog.text()).toContain("永久删除");
    await dialog.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    expect(workRecordDelete).toHaveBeenCalledWith("/ws", activeCollection.id);
  });

  it("shows partial delete failures", async () => {
    vi.mocked(workRecordDelete).mockResolvedValue({
      deleted: true,
      collection_id: activeCollection.id,
      terminated_session_ids: [],
      deleted_members: [],
      failed_members: [{ ...member, stage: "delete", reason: "locked transcript" }],
    });
    const { wrapper } = await mountView();
    await wrapper.find(`[data-testid=delete-${activeCollection.id}]`).trigger("click");
    await flushPromises();
    await wrapper.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    const failures = wrapper.find("[data-testid=delete-failures]");
    expect(failures.exists()).toBe(true);
    expect(failures.text()).toContain("locked transcript");
  });

  it("blocks deleting a collection when one of its members is open in a tab", async () => {
    runtimeMock.liveConversationMembers.mockReturnValue([
      { agent: "codex", conversation_id: conversationId },
    ]);

    const { wrapper } = await mountView();
    await wrapper.find(`[data-testid=delete-${activeCollection.id}]`).trigger("click");
    await flushPromises();

    expect(runtimeMock.liveConversationMembers).toHaveBeenCalledWith([member]);
    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.text()).toContain("已在打开的标签中运行");
    expect(dialog.find("[data-testid=quiet-delete-confirm]").exists()).toBe(false);
    expect(workRecordDelete).not.toHaveBeenCalled();
    // The old behavior force-closed the tab; D-23 blocks instead.
    expect(runtimeMock.closeLiveConversationSessions).not.toHaveBeenCalled();
  });

  it("refreshes both ledger and provider conversations via the session push", async () => {
    await mountView();
    useWorkRecordsStore().notifySessionActivity("/ws");
    await flushPromises();
    await flushPromises();

    expect(workRecordList).toHaveBeenCalledTimes(2);
    expect(conversationList).toHaveBeenCalledTimes(2);
  });

  it("restores unfiled immediately after removing a member", async () => {
    const { wrapper } = await mountView();
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [{ ...activeCollection, members: [] }],
    });
    vi.mocked(workRecordRemoveMember).mockResolvedValue({ removed: true, member_key: member.member_key });
    const remove = wrapper.findAll("button").find((button) => button.attributes("title") === "移出");
    await remove!.trigger("click");
    await flushPromises();

    expect(workRecordList).toHaveBeenCalledTimes(2);
    expect(wrapper.find(`[data-testid=collection] [data-testid="resume-${member.member_key}"]`).exists()).toBe(false);
    expect(wrapper.find("[data-testid^='unfiled-']").text()).toContain("Provider");
  });

  it("resolves pending new provider tabs after a session push", async () => {
    await mountView();
    runtimeMock.resolvePendingConversationAssociations.mockClear();
    useWorkRecordsStore().notifySessionActivity("/ws");
    await flushPromises();
    await flushPromises();

    expect(runtimeMock.resolvePendingConversationAssociations).toHaveBeenLastCalledWith([provider]);
  });

  it("does not embed an All Sessions mode inside Work Records", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.find("[data-testid=all-sessions]").exists()).toBe(false);
    expect(wrapper.findComponent({ name: "ConversationsPane" }).exists()).toBe(false);
  });



  it("folds a collection child under its parent by default", async () => {
    const childId = "child-1";
    const parent = { ...provider, conversation_id: "parent-1", title: "Parent", parent_thread_id: null };
    const child = { ...provider, conversation_id: childId, title: "Child", parent_thread_id: "parent-1" };
    const collection: WorkRecordListResult["collections"][number] = {
      ...activeCollection,
      members: [
        { ...member, member_key: "codex:parent-1", conversation_id: "parent-1" },
        { ...member, member_key: "codex:child-1", conversation_id: childId },
      ],
    };
    useWorkspaceExplorerStore().conversations = [parent, child];
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [collection],
      active_collection_id: collection.id,
      unfiled: [],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    expect(wrapper.text()).toContain("Parent");
    expect(wrapper.text()).not.toContain("Child");
    await wrapper.find('[data-testid="member-toggle-codex:parent-1"]').trigger("click");
    expect(wrapper.text()).toContain("Child");
  });

  it("uses a leading indent so deep member actions stay inside the card", async () => {
    const parent = { ...provider, conversation_id: "parent-1", title: "P".repeat(160), parent_thread_id: null };
    const child = { ...provider, conversation_id: "child-1", title: "C".repeat(160), parent_thread_id: "parent-1" };
    const collection: WorkRecordListResult["collections"][number] = {
      ...activeCollection,
      members: [
        { ...member, member_key: "codex:parent-1", conversation_id: "parent-1" },
        { ...member, member_key: "codex:child-1", conversation_id: "child-1" },
      ],
    };
    useWorkspaceExplorerStore().conversations = [parent, child];
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [collection],
      active_collection_id: collection.id,
      unfiled: [],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    await wrapper.find('[data-testid="member-toggle-codex:parent-1"]').trigger("click");
    const rows = wrapper.findAll(".work-record-members li");
    expect(rows).toHaveLength(2);
    expect(rows[1].attributes("style")).toBeUndefined();
    expect(rows[1].find(".member-tree-indent").attributes("style")).toContain("width: 14px");
  });

  it("folds unfiled child sessions under their parent", async () => {
    const parent = { ...provider, conversation_id: "parent-1", title: "Unfiled Parent", parent_thread_id: null };
    const child = { ...provider, conversation_id: "child-1", title: "Unfiled Child", parent_thread_id: "parent-1" };
    useWorkspaceExplorerStore().conversations = [parent, child];
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [{ ...activeCollection, members: [] }],
      unfiled: [parent, child],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    expect(wrapper.text()).toContain("Unfiled Parent");
    expect(wrapper.text()).not.toContain("Unfiled Child");
    await wrapper.find('[data-testid="unfiled-toggle-codex:parent-1"]').trigger("click");
    expect(wrapper.text()).toContain("Unfiled Child");
  });

  it("resumes a collection member through the conversation preflight chain", async () => {
    const { wrapper } = await mountView();
    await wrapper.find(`[data-testid="resume-${member.member_key}"]`).trigger("click");
    await flushPromises();

    expect(conversationPreflight).toHaveBeenCalledWith("/ws", member.conversation_id, "codex");
    expect(runtimeMock.createTab).toHaveBeenCalledWith("codex", member.conversation_id, false);
  });

  it("renames a collection through an inline editor only after clicking rename", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.find("[data-testid=collection-rename-input]").exists()).toBe(false);
    await wrapper.find("[data-testid=rename-active-1]").trigger("click");
    const input = wrapper.find("[data-testid=collection-rename-input]");
    expect(input.exists()).toBe(true);
    await input.setValue("Renamed record");
    await input.trigger("keydown.enter");
    await flushPromises();
    expect(workRecordRename).toHaveBeenCalledWith("/ws", "active-1", "Renamed record");
  });

  function fakeDataTransfer(initial: Record<string, string> = {}) {
    const data = new Map(Object.entries(initial));
    return {
      effectAllowed: "none",
      setData: vi.fn((type: string, value: string) => data.set(type, value)),
      getData: vi.fn((type: string) => data.get(type) ?? ""),
    };
  }

  it("persists member drag reorder inside a collection", async () => {
    const first = { ...member, member_key: "codex:first", conversation_id: "first" };
    const second = { ...member, member_key: "codex:second", conversation_id: "second" };
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [{ ...activeCollection, members: [first, second] }],
      unfiled: [],
    });
    vi.mocked(workRecordReorderMembers).mockResolvedValue({
      collection: { ...activeCollection, members: [second, first] },
    });
    const wrapper = mount(WorkRecordsView, { props: { workspace: "/ws" }, global: { plugins: [i18n] } });
    await flushPromises();
    const transfer = fakeDataTransfer({
      "application/x-aisc-work-record-member": JSON.stringify({
        collectionId: "active-1",
        memberKey: "codex:first",
        agent: "codex",
        conversationId: "first",
      }),
    });
    await wrapper.find("[data-testid='member-codex:second']").trigger("drop", { dataTransfer: transfer });
    await flushPromises();
    expect(workRecordReorderMembers).toHaveBeenCalledWith("/ws", "active-1", ["codex:second", "codex:first"]);
  });

  it("moves an unfiled conversation into a collection by drag", async () => {
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [{ ...activeCollection, members: [{ ...member, member_key: "codex:target", conversation_id: "target" }] }],
    });
    vi.mocked(workRecordReorderMembers).mockResolvedValue({
      collection: { ...activeCollection, members: [member] },
    });
    vi.mocked(workRecordAddMember).mockResolvedValue({ member });
    const wrapper = mount(WorkRecordsView, { attachTo: document.body, props: { workspace: "/ws" }, global: { plugins: [i18n] } });
    await flushPromises();
    const transfer = fakeDataTransfer({
      "application/x-aisc-work-record-member": JSON.stringify({
        collectionId: null,
        memberKey: member.member_key,
        agent: "codex",
        conversationId: member.conversation_id,
      }),
    });
    await wrapper.find("[data-testid='member-codex:target']").trigger("drop", { dataTransfer: transfer });
    await flushPromises();
    expect(workRecordMoveMember).not.toHaveBeenCalled();
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).text()).toContain(provider.title);
    expect(workRecordReorderMembers).toHaveBeenCalledWith("/ws", "active-1", [member.member_key, "codex:target"]);
  });

  it("persists collection drag reorder", async () => {
    vi.mocked(workRecordReorderCollections).mockResolvedValue({
      collections: [archivedCollection, activeCollection],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    await wrapper.find("[data-testid=show-archived]").setValue(true);
    const transfer = fakeDataTransfer({
      "application/x-aisc-work-record-collection": "active-1",
    });
    await wrapper.find("[data-id=archived-1]").trigger("drop", { dataTransfer: transfer });
    await flushPromises();
    expect(workRecordReorderCollections).toHaveBeenCalledWith("/ws", ["archived-1", "active-1"]);
  });

  it("offers move targets from a member context menu", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    vi.mocked(conversationList).mockResolvedValue({ schema_version: 1, conversations: [provider] });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { teleport: true } },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="unfiled-${provider.agent}:${provider.conversation_id}"]`).trigger("contextmenu", { clientX: 20, clientY: 30 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    expect(menu.exists()).toBe(true);
    expect(menu.text()).toContain("恢复");
    expect(menu.text()).toContain("移入工作记录");
    expect(menu.text()).toContain("Feature");
  });

  it("removes the ledger member automatically after context-menu delete", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    vi.mocked(workRecordList).mockResolvedValue({ ...listResult(), unfiled: [] });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { Teleport: { template: '<div><slot /></div>' } } },
    });
    await flushPromises();
    vi.mocked(conversationDelete).mockResolvedValue({ deleted: true, conversation_id: conversationId, agent: "codex" });
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu", { clientX: 10, clientY: 10 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    expect(menu.exists()).toBe(true);
    const del = menu.findAll("button").find((b) => b.text() === "删除")!;
    await del.trigger("click");
    await flushPromises();
    await wrapper.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    expect(conversationDelete).toHaveBeenCalled();
    expect(workRecordRemoveMember).toHaveBeenCalledWith("/ws", "active-1", "codex", conversationId);
    expect(workRecordList).toHaveBeenCalledTimes(2); // initial load + joined refresh after member removal
  });

  it("blocks deleting a conversation that is open in a live tab (b20)", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    runtimeMock.liveConversationMembers.mockReturnValue([
      { agent: "codex", conversation_id: conversationId },
    ]);
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { Teleport: { template: '<div><slot /></div>' } } },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu", { clientX: 10, clientY: 10 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    const del = menu.findAll("button").find((b) => b.text() === "删除")!;
    await del.trigger("click");
    await flushPromises();

    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.exists()).toBe(true);
    expect(dialog.text()).toContain("先关闭对应标签");
    expect(dialog.find("[data-testid=quiet-delete-confirm]").exists()).toBe(false);
    expect(runtimeMock.liveConversationMembers).toHaveBeenCalledWith([
      { agent: "codex", conversation_id: conversationId },
    ]);
    expect(runtimeMock.closeLiveConversationSessions).not.toHaveBeenCalled();
    expect(conversationDelete).not.toHaveBeenCalled();
  });

  it("deletes a conversation when no tab has it open (b20)", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    vi.mocked(workRecordList).mockResolvedValue({ ...listResult(), unfiled: [] });
    vi.mocked(conversationDelete).mockResolvedValue({ deleted: true, conversation_id: conversationId, agent: "codex" });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { Teleport: { template: '<div><slot /></div>' } } },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu", { clientX: 10, clientY: 10 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    const del = menu.findAll("button").find((b) => b.text() === "删除")!;
    await del.trigger("click");
    await flushPromises();
    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.find("[data-testid=quiet-delete-confirm]").exists()).toBe(true);
    await dialog.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    expect(conversationDelete).toHaveBeenCalledWith("/ws", conversationId, "codex");
    expect(runtimeMock.closeLiveConversationSessions).not.toHaveBeenCalled();
  });

  it("blocks deleting a /new conversation whose tab is live (b33 D-23)", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    // The record is filed (not unfiled), so only the open-tab criterion can
    // block it — exactly the `/new`-minted conversation D-23 reports.
    vi.mocked(workRecordList).mockResolvedValue({ ...listResult(), unfiled: [] });
    runtimeMock.liveConversationMembers.mockResolvedValue([
      { agent: "codex", conversation_id: conversationId },
    ]);
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { Teleport: { template: '<div><slot /></div>' } } },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu", { clientX: 10, clientY: 10 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    const del = menu.findAll("button").find((b) => b.text() === "删除")!;
    await del.trigger("click");
    await flushPromises();

    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.exists()).toBe(true);
    expect(dialog.text()).toContain("先关闭对应标签");
    expect(dialog.find("[data-testid=quiet-delete-confirm]").exists()).toBe(false);
    expect(conversationDelete).not.toHaveBeenCalled();
  });

  it("allows deleting an unfiled conversation with no open tab", async () => {
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [provider];
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n], stubs: { Teleport: { template: '<div><slot /></div>' } } },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="unfiled-${provider.agent}:${provider.conversation_id}"]`).trigger("contextmenu", { clientX: 10, clientY: 10 });
    await flushPromises();
    const menu = wrapper.find("[data-testid=work-record-context-menu]");
    const del = menu.findAll("button").find((b) => b.text() === "删除")!;
    await del.trigger("click");
    await flushPromises();

    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.exists()).toBe(true);
    expect(dialog.text()).toContain("确定删除");
    expect(dialog.find("[data-testid=quiet-delete-confirm]").exists()).toBe(true);
    expect(conversationDelete).not.toHaveBeenCalled();
  });

  it("keeps long member rows bounded by the work record card", async () => {
    const source = componentSource;
    expect(source).toContain(".work-record {");
    expect(source).toContain("max-width:100%;");
    expect(source).toContain(".work-record-members, .work-record-failures ul {");
    expect(source).toContain("grid-template-columns:minmax(0,1fr);");
    expect(source).toContain(".work-record-members li, .unfiled-row {");
    expect(source).toContain("min-width:0;");
    expect(source).toContain(".member-title {");
    expect(source).toContain("overflow:hidden;");
  });

  it("disables resume for a missing transcript", async () => {
    vi.mocked(workRecordList).mockResolvedValue({ ...listResult(), conversations: [], unfiled: [] });
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [];
    vi.mocked(conversationList).mockResolvedValue({ schema_version: 1, conversations: [] });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    const button = wrapper.find(`[data-testid="resume-${member.member_key}"]`);
    expect(button.exists()).toBe(true);
    expect(button.attributes("disabled")).toBeDefined();
  });
});

  // --- v2.1.16 b2 (feedback #11): Work Records usability five items ---

  it("opens the read-only viewer on member row left click", async () => {
    const { wrapper, explorer } = await mountView();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("click");
    expect(explorer.conversationViewer).toEqual({
      agent: "codex",
      conversationId: conversationId,
      title: "Provider",
    });
  });

  it("opens the read-only viewer on unfiled row left click", async () => {
    const { wrapper, explorer } = await mountView();
    await wrapper.find(`[data-testid="unfiled-codex:${conversationId}"]`).trigger("click");
    expect(explorer.conversationViewer?.conversationId).toBe(conversationId);
  });

  it("carries the whole subtree when dragging a parent member", async () => {
    const parent = { ...provider, conversation_id: "parent-1", title: "Parent", parent_thread_id: null };
    const child = { ...provider, conversation_id: "child-1", title: "Child", parent_thread_id: "parent-1" };
    const grandchild = { ...provider, conversation_id: "grandchild-1", title: "Grand", parent_thread_id: "child-1" };
    const sibling = { ...provider, conversation_id: "sibling-1", title: "Sibling", parent_thread_id: null };
    useWorkspaceExplorerStore().conversations = [parent, child, grandchild, sibling];
    const collection = {
      ...activeCollection,
      members: [
        { ...member, member_key: "codex:parent-1", conversation_id: "parent-1" },
        { ...member, member_key: "codex:child-1", conversation_id: "child-1" },
        { ...member, member_key: "codex:grandchild-1", conversation_id: "grandchild-1" },
        { ...member, member_key: "codex:sibling-1", conversation_id: "sibling-1" },
      ],
    };
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      collections: [collection],
      unfiled: [],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    await wrapper.find('[data-testid="member-toggle-codex:parent-1"]').trigger("click");
    await flushPromises();
    const row = wrapper.find('[data-testid="member-codex:parent-1"]');
    expect(row.exists()).toBe(true);
    await row.trigger("dragstart", { dataTransfer: { setData: vi.fn(), effectAllowed: null } });
    // dragstart payload content is asserted via the component's exposed helper in
    // the store-level test below; here we assert the drag payload builder output
    // through the same JSON contract used by drop.
    const vm = wrapper.vm as unknown as {
      buildMemberDragSubtree?: (collectionId: string, memberKey: string) => string[];
    };
    expect(vm.buildMemberDragSubtree?.("active-1", "codex:parent-1")).toEqual([
      "codex:parent-1",
      "codex:child-1",
      "codex:grandchild-1",
    ]);
  });

  it("creates a tracked session from a Work Record plus button", async () => {
    const { wrapper } = await mountView();
    runtimeMock.createTrackedTab.mockClear();
    runtimeMock.lastCreatedTabId = "previously-opened-tab";
    vi.mocked(workRecordList).mockClear();
    const button = wrapper.find("[data-testid=new-session-active-1]");
    button.element.getBoundingClientRect = () => ({ left: 12, bottom: 24, width: 16, height: 16 }) as DOMRect;
    await button.trigger("click");
    expect(runtimeMock.createTrackedTab).not.toHaveBeenCalled();
    const menu = document.querySelector(".tab-new-menu")!;
    const directory = menu.querySelector("input")!;
    directory.value = "src";
    directory.dispatchEvent(new Event("input", { bubbles: true }));
    await wrapper.vm.$nextTick();
    (menu.querySelector('[data-agent="codex"]') as HTMLElement).click();
    await flushPromises();
    expect(runtimeMock.createTrackedTab).toHaveBeenCalledWith("codex", "active-1", "src");
    expect(vi.mocked(workRecordList).mock.calls.length).toBeGreaterThanOrEqual(1);
    expect(wrapper.find("[data-testid=work-record-session-error]").exists()).toBe(false);
  });

  it("retains a readable error and closes only a failed fork tab", async () => {
    const { wrapper } = await mountView();
    const explorer = useWorkspaceExplorerStore();
    const resumeSpy = vi.spyOn(explorer, "resumeConversation").mockImplementation(async () => {
      runtimeMock.lastCreatedTabId = "failed-tab";
      return true;
    });
    runtimeMock.waitForTabSession.mockResolvedValueOnce({
      tabId: "failed-tab", error: "provider launch failed",
    });
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu");
    await flushPromises();
    const menuNode = document.querySelector<HTMLElement>("[data-testid=work-record-context-menu]");
    const forkButton = Array.from(menuNode!.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "分支会话",
    );
    forkButton!.click();
    await flushPromises();
    expect(resumeSpy).toHaveBeenCalledWith(provider, true);
    expect(runtimeMock.waitForTabSession).toHaveBeenCalledWith("failed-tab");
    expect(runtimeMock.removeTab).toHaveBeenCalledWith("failed-tab");
    expect(wrapper.find("[data-testid=work-record-session-error]").text()).toContain("provider launch failed");
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).exists()).toBe(true);
    resumeSpy.mockRestore();
  });

  it("offers fork from the context menu but scopes new sessions to record controls", async () => {
    const { wrapper } = await mountView();
    const explorer = useWorkspaceExplorerStore();
    const resumeSpy = vi.spyOn(explorer, "resumeConversation").mockResolvedValue(true);
    runtimeMock.createTab.mockClear();
    vi.mocked(workRecordList).mockClear();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu");
    await flushPromises();
    // The menu teleports to <body>; query the document instead of the wrapper.
    const menuNode = document.querySelector<HTMLElement>("[data-testid=work-record-context-menu]");
    expect(menuNode).not.toBeNull();
    const menuButtons = Array.from(menuNode!.querySelectorAll("button"));
    const forkButton = menuButtons.find((b) => b.textContent?.trim() === "分支会话");
    const newButton = menuButtons.find((b) => b.textContent?.trim() === "新建会话");
    expect(forkButton).toBeTruthy();
    expect(newButton).toBeUndefined();
    forkButton!.click();
    await flushPromises();
    expect(resumeSpy).toHaveBeenCalledWith(provider, true);
    expect(vi.mocked(workRecordList).mock.calls.length).toBeGreaterThanOrEqual(1);
    resumeSpy.mockRestore();
  });

  it("shows a loading placeholder instead of missing reference while conversations load", async () => {
    useWorkspaceExplorerStore().conversations = [];
    useWorkspaceExplorerStore().conversationsLoading = true;
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    const row = wrapper.find(`[data-testid="member-${member.member_key}"]`);
    expect(row.exists()).toBe(true);
    expect(row.text()).toContain("加载中");
    expect(row.text()).not.toContain("引用缺失");
    const explorer = useWorkspaceExplorerStore();
    explorer.conversationsLoading = false;
    explorer.conversations = [provider];
    await flushPromises();
    expect(wrapper.find(`[data-testid="member-${member.member_key}"]`).text()).toContain("Provider");
  });

  it("cascades delete to same-titled hidden conversations", async () => {
    const full = { ...provider, title: "同".repeat(256), title_cursor: "first", title_key: "a" };
    const twin = { ...full, conversation_id: "hidden-twin-1" };
    const prefix = { ...full, title_key: "b", conversation_id: "prefix-only" };
    const unknown = { ...full, title_key: undefined, conversation_id: "unknown" };
    const explorer = useWorkspaceExplorerStore();
    explorer.workspace = "/ws";
    explorer.conversations = [full, twin, prefix, unknown];
    vi.mocked(conversationList).mockResolvedValue({
      schema_version: 1,
      conversations: [full, twin, prefix, unknown],
    });
    vi.mocked(workRecordList).mockResolvedValue({
      ...listResult(),
      unfiled: [],
    });
    const wrapper = mount(WorkRecordsView, {
      props: { workspace: "/ws" },
      global: { plugins: [i18n] },
    });
    await flushPromises();
    await wrapper.find(`[data-testid="member-${member.member_key}"]`).trigger("contextmenu");
    await flushPromises();
    const menuNode = document.querySelector<HTMLElement>("[data-testid=work-record-context-menu]");
    const deleteButton = Array.from(menuNode!.querySelectorAll("button")).find((b) => b.textContent?.trim() === "删除");
    deleteButton!.click();
    await flushPromises();
    const dialog = wrapper.find("[data-testid=quiet-delete-dialog]");
    expect(dialog.exists()).toBe(true);
    expect(dialog.text()).toContain("2");
    expect(dialog.text()).toContain("同名");
    await dialog.find("[data-testid=quiet-delete-confirm]").trigger("click");
    await flushPromises();
    const deleted = vi.mocked(conversationDelete).mock.calls.map((call) => call[1]);
    expect(deleted.sort()).toEqual([conversationId, "hidden-twin-1"].sort());
  });
