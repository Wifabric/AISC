import { computed, ref } from "vue";
import { defineStore } from "pinia";
import * as ipc from "../lib/ipc";
import type { ExtensionModuleDefinition, ExtensionModuleDocument, ExtensionModuleMember } from "../lib/ipc";
import { BUILTIN_EXTENSION_MODULES } from "../features/workspace-explorer/moduleCatalog";

export const moduleMemberKey = (member: ExtensionModuleMember) => `${member.kind}:${member.identity}`;
export const copyModule = (module: ExtensionModuleDefinition): ExtensionModuleDefinition =>
  JSON.parse(JSON.stringify(module)) as ExtensionModuleDefinition;

// D-17: built-ins migrate into the persisted definitions on the first built-in
// mutation. Deleting one is then a real removal from persisted state (not a
// hide flag), and reinstalling appends the offline catalog definition again.
// Until that migration, `hidden_builtin_ids` still carries earlier deletions.
export const BUILTIN_SEED_VERSION = 1;

const dedupeMembers = (members: ExtensionModuleMember[]): ExtensionModuleMember[] => {
  const seen = new Set<string>();
  return members.filter(member => {
    const key = moduleMemberKey(member);
    if (seen.has(key)) return false;
    seen.add(key); return true;
  });
};

// b16: deleting a module cascades to its members by reference count. A member
// also referenced by a surviving module is protected and stays in that module;
// a member unique to the deleted module is deleted with it. Members live inside
// each definition, so the cascade must never strip a shared member from the
// surviving module that still references it.
const cascadeRemove = (
  definitions: ExtensionModuleDefinition[],
  moduleId: string,
): ExtensionModuleDefinition[] => {
  const removed = definitions.find(module => module.id === moduleId);
  const survivors = definitions.filter(module => module.id !== moduleId);
  if (!removed) return survivors;
  const surviving = new Set(survivors.flatMap(module => module.members.map(moduleMemberKey)));
  const exclusive = new Set(removed.members.map(moduleMemberKey).filter(key => !surviving.has(key)));
  return survivors.map(module => ({
    ...module,
    members: module.members.filter(member => !exclusive.has(moduleMemberKey(member))),
  }));
};

export const useExtensionModulesStore = defineStore("extensionModules", () => {
  const document = ref<ExtensionModuleDocument | null>(null);
  const busy = ref(false);
  const error = ref<string | null>(null);
  const isBuiltin = (id: string) => BUILTIN_EXTENSION_MODULES.some(m => m.id === id);
  const seeded = (doc: ExtensionModuleDocument | null) => doc?.builtin_seed_version === BUILTIN_SEED_VERSION;
  const materialize = (doc: ExtensionModuleDocument): ExtensionModuleDefinition[] => {
    if (seeded(doc)) return [...doc.definitions];
    const definitions = [...doc.definitions];
    const present = new Set(definitions.map(m => m.id));
    for (const builtin of BUILTIN_EXTENSION_MODULES) {
      if (doc.hidden_builtin_ids.includes(builtin.id) || present.has(builtin.id)) continue;
      definitions.push(copyModule(builtin));
      present.add(builtin.id);
    }
    return definitions;
  };
  const legacyBuiltins = computed(() => seeded(document.value)
    ? []
    : BUILTIN_EXTENSION_MODULES.filter(m => !document.value?.hidden_builtin_ids.includes(m.id)));
  const modules = computed(() => [...legacyBuiltins.value, ...document.value?.definitions ?? []]);
  const installedBuiltinIds = computed(() => new Set([
    ...legacyBuiltins.value.map(m => m.id),
    ...(document.value?.definitions ?? []).filter(m => isBuiltin(m.id)).map(m => m.id),
  ]));
  const availableBuiltins = computed(() => BUILTIN_EXTENSION_MODULES.filter(m => !installedBuiltinIds.value.has(m.id)));
  const message = (e: unknown) => {
    const err = e as { technical_detail?: string; message?: string };
    return err.technical_detail || err.message || String(e);
  };
  async function load() {
    if (busy.value) return;
    busy.value = true; error.value = null;
    try { document.value = await ipc.loadExtensionModules(); }
    catch (e) { document.value = null; error.value = message(e); }
    finally { busy.value = false; }
  }
  async function persist(next: ExtensionModuleDocument): Promise<boolean> {
    if (busy.value || !document.value) return false;
    busy.value = true; error.value = null;
    try {
      document.value = await ipc.saveExtensionModules(document.value.revision, next);
      return true;
    } catch (e) { error.value = message(e); return false; }
    finally { busy.value = false; }
  }
  async function save(module: ExtensionModuleDefinition) {
    if (!document.value || isBuiltin(module.id)) return false;
    const definition = copyModule(module);
    definition.name = definition.name.trim();
    definition.members = dedupeMembers(definition.members);
    return persist({ ...document.value, definitions: [
      ...document.value.definitions.filter(m => m.id !== definition.id), definition,
    ] });
  }
  // Built-in members can be removed one by one without deleting the module.
  async function saveBuiltinMembers(moduleId: string, members: ExtensionModuleMember[]) {
    if (!document.value || !isBuiltin(moduleId)) return false;
    const definitions = materialize(document.value);
    const index = definitions.findIndex(m => m.id === moduleId);
    if (index < 0) return false;
    definitions[index] = { ...definitions[index]!, members: dedupeMembers(members) };
    return persist({ ...document.value, definitions, hidden_builtin_ids: [], builtin_seed_version: BUILTIN_SEED_VERSION });
  }
  async function remove(id: string) {
    if (!document.value) return false;
    if (!isBuiltin(id)) {
      return persist({ ...document.value, definitions: document.value.definitions.filter(m => m.id !== id) });
    }
    const definitions = cascadeRemove(materialize(document.value), id);
    return persist({ ...document.value, definitions, hidden_builtin_ids: [], builtin_seed_version: BUILTIN_SEED_VERSION });
  }
  async function reinstall(id: string) {
    const builtin = BUILTIN_EXTENSION_MODULES.find(m => m.id === id);
    if (!document.value || !builtin) return false;
    const definitions = materialize(document.value).filter(m => m.id !== id);
    definitions.push(copyModule(builtin));
    return persist({ ...document.value, definitions, hidden_builtin_ids: [], builtin_seed_version: BUILTIN_SEED_VERSION });
  }
  return { document, modules, availableBuiltins, busy, error, load, save, saveBuiltinMembers, remove, reinstall, isBuiltin };
});
