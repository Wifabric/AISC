import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { BUILTIN_SEED_VERSION, moduleMemberKey, useExtensionModulesStore } from "../extensionModules";
import type { ExtensionModuleDocument } from "../../lib/ipc";
const ipc = vi.hoisted(() => ({ loadExtensionModules: vi.fn(), saveExtensionModules: vi.fn(), extensionsCall: vi.fn() }));
vi.mock("../../lib/ipc", () => ipc);
const member = { kind: "skills" as const, identity: "owner/repo:skill", name: "Skill", source_url: "https://github.com/owner/repo" };
const module = { id: "qa", name: "QA", members: [member, member] };
let disk: ExtensionModuleDocument;
beforeEach(() => {
  setActivePinia(createPinia()); vi.clearAllMocks();
  disk = { schema_version: 1, revision: 0, definitions: [], hidden_builtin_ids: [] };
  ipc.loadExtensionModules.mockImplementation(async () => structuredClone(disk));
  ipc.saveExtensionModules.mockImplementation(async (revision, document) => {
    expect(revision).toBe(disk.revision);
    disk = JSON.parse(JSON.stringify({ ...document, revision: revision + 1 }));
    return structuredClone(disk);
  });
});
describe("module definitions", () => {
  it("ships offline research and development defaults without installing them", async () => {
    const store = useExtensionModulesStore(); await store.load();
    expect(store.modules.map(m => m.name)).toEqual(["科研基础", "开发基础"]);
    expect(store.modules.flatMap(m => m.members)).toHaveLength(4);
    expect(store.availableBuiltins).toHaveLength(0);
    expect(store.isBuiltin(store.modules[0]!.id)).toBe(true);
    expect(ipc.extensionsCall).not.toHaveBeenCalled();
  });
  it("deletes a built-in from persisted state and reinstalls it from the offline definition", async () => {
    const store = useExtensionModulesStore(); await store.load();
    const id = store.modules[0]!.id;
    expect(await store.remove(id)).toBe(true);
    expect(store.modules.map(m => m.id)).not.toContain(id);
    // true delete: the definition is gone from persisted state, not hidden.
    expect(disk.definitions.map(m => m.id)).not.toContain(id);
    expect(disk.builtin_seed_version).toBe(BUILTIN_SEED_VERSION);
    expect(disk.hidden_builtin_ids).toEqual([]);
    expect(store.availableBuiltins.map(m => m.id)).toContain(id);
    // a fresh store reads the deletion back; the catalog default does not reappear.
    setActivePinia(createPinia());
    const reloaded = useExtensionModulesStore(); await reloaded.load();
    expect(reloaded.modules.map(m => m.id)).not.toContain(id);
    expect(reloaded.availableBuiltins.map(m => m.id)).toContain(id);
    // reinstall appends the offline catalog definition again.
    expect(await reloaded.reinstall(id)).toBe(true);
    expect(reloaded.modules.find(m => m.id === id)?.members).toHaveLength(2);
    expect(disk.definitions.find(m => m.id === id)?.members).toHaveLength(2);
    expect(reloaded.availableBuiltins).toHaveLength(0);
  });
  it("removes one built-in member without deleting the module", async () => {
    const store = useExtensionModulesStore(); await store.load();
    const builtin = store.modules[0]!;
    expect(await store.saveBuiltinMembers(builtin.id, builtin.members.slice(1))).toBe(true);
    expect(store.modules.find(m => m.id === builtin.id)?.members).toHaveLength(1);
    expect(disk.definitions.find(m => m.id === builtin.id)?.members).toHaveLength(1);
    // sibling defaults were materialized alongside; the module list is unchanged.
    expect(store.modules).toHaveLength(2);
    // the persisted built-in starts from the offline definition, not a catalog refresh.
    expect(disk.builtin_seed_version).toBe(BUILTIN_SEED_VERSION);
  });
  it("deduplicates, persists across store recreation, and deletes only definitions", async () => {
    let store = useExtensionModulesStore(); await store.load();
    expect(await store.save(module)).toBe(true);
    expect(store.modules.find(m => m.id === "qa")?.members).toHaveLength(1);
    setActivePinia(createPinia()); store = useExtensionModulesStore(); await store.load();
    expect(store.modules.find(m => m.id === "qa")?.name).toBe("QA");
    await store.remove("qa");
    expect(disk.definitions).toHaveLength(0);
    expect(ipc.extensionsCall).not.toHaveBeenCalled();
  });
  it("retains saved data on a conflicting save and does not silently retry overwrite", async () => {
    const store = useExtensionModulesStore(); await store.load(); await store.save(module);
    ipc.saveExtensionModules.mockRejectedValueOnce({ technical_detail: "revision conflict" });
    expect(await store.save({ ...module, name: "Draft" })).toBe(false);
    expect(store.modules.find(m => m.id === "qa")?.name).toBe("QA");
    expect(store.error).toBe("revision conflict");
    expect(ipc.saveExtensionModules).toHaveBeenCalledTimes(2);
  });
  it("does not replace an unreadable or unsupported document", async () => {
    ipc.loadExtensionModules.mockRejectedValueOnce(new Error("Unsupported schema"));
    const store = useExtensionModulesStore(); await store.load();
    expect(await store.save(module)).toBe(false);
    expect(ipc.saveExtensionModules).not.toHaveBeenCalled();
    expect(store.document).toBeNull();
  });
});
describe("built-in cascade delete", () => {
  it("keeps members shared with a surviving module and drops exclusive members", async () => {
    const store = useExtensionModulesStore(); await store.load();
    const research = store.modules.find(m => m.id === "aisc-research-basics-v1")!;
    const development = store.modules.find(m => m.id === "aisc-development-basics-v1")!;
    const shared = research.members[0]!;
    const exclusive = research.members[1]!;
    // development adopts the shared member first, making it referenced twice.
    expect(await store.saveBuiltinMembers(development.id, [...development.members, shared])).toBe(true);
    expect(await store.remove(research.id)).toBe(true);
    expect(store.modules.map(m => m.id)).not.toContain(research.id);
    const survivor = store.modules.find(m => m.id === development.id)!;
    expect(survivor.members.map(moduleMemberKey)).toContain(moduleMemberKey(shared));
    expect(store.modules.flatMap(m => m.members.map(moduleMemberKey))).not.toContain(moduleMemberKey(exclusive));
    expect(disk.definitions.flatMap(m => m.members.map(moduleMemberKey))).not.toContain(moduleMemberKey(exclusive));
    expect(disk.builtin_seed_version).toBe(BUILTIN_SEED_VERSION);
    // the reference count survives a fresh read of the persisted document.
    setActivePinia(createPinia());
    const reloaded = useExtensionModulesStore(); await reloaded.load();
    const persisted = reloaded.modules.find(m => m.id === development.id)!;
    expect(persisted.members.map(moduleMemberKey)).toContain(moduleMemberKey(shared));
    expect(reloaded.modules.flatMap(m => m.members.map(moduleMemberKey))).not.toContain(moduleMemberKey(exclusive));
  });
});
