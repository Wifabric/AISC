/** b7 / D-11: runtime management-folder watcher triggers incremental sync. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useExtensionsStore } from "../extensions";
import { extensionsCall } from "../../lib/ipc";

vi.mock("../../lib/ipc", () => ({ extensionsCall: vi.fn() }));

const listeners: Record<string, (event: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: vi.fn(async (name: string, callback: (event: { payload: unknown }) => void) => {
    listeners[name] = callback;
    return () => {};
  }),
}));

const call = vi.mocked(extensionsCall);

beforeEach(() => {
  setActivePinia(createPinia());
  call.mockReset();
  call.mockImplementation(async (params: any) =>
    params.op === "list" ? { items: [] } : {});
});

describe("D-11 cc-switch management folder sync", () => {
  it("syncs one changed folder through the data plane", async () => {
    const store = useExtensionsStore();
    store.setContext("/ws", "rid-1");

    await store.syncManagementFolder(["new-skill"]);
    expect(call).toHaveBeenCalledWith(expect.objectContaining({
      op: "sync-management", workspace: "/ws", runtimeId: "rid-1", id: "new-skill",
    }));

    call.mockClear();
    await store.syncManagementFolder([]);
    const params = call.mock.calls[0][0] as any;
    expect(params.op).toBe("sync-management");
    expect(params.id).toBeUndefined();
  });

  it("listens on the management folder and refreshes skills after increment", async () => {
    const store = useExtensionsStore();
    store.setContext("/ws", "rid-1");
    await store.startManagementWatch();
    expect(listeners["extensions://management-changed"]).toBeTypeOf("function");

    listeners["extensions://management-changed"]({
      payload: { workspace: "/ws", ids: ["deleted-skill"], full: false },
    });

    await vi.waitFor(() => {
      expect(call).toHaveBeenCalledWith(expect.objectContaining({
        op: "sync-management", id: "deleted-skill",
      }));
      expect(call).toHaveBeenCalledWith(expect.objectContaining({
        op: "list", kind: "skills",
      }));
    });
    store.stopManagementWatch();
  });

  it("full-syncs on watcher overflow and ignores another workspace", async () => {
    const store = useExtensionsStore();
    store.setContext("/ws", "rid-1");
    await store.startManagementWatch();

    listeners["extensions://management-changed"]({
      payload: { workspace: "/other", ids: ["a"], full: false },
    });
    await Promise.resolve();
    expect(call).not.toHaveBeenCalled();

    listeners["extensions://management-changed"]({
      payload: { workspace: "/ws", ids: ["a"], full: true },
    });
    await vi.waitFor(() => {
      const sync = call.mock.calls
        .map(([params]) => params as any)
        .find((params) => params.op === "sync-management");
      expect(sync).toBeDefined();
      expect(sync.id).toBeUndefined();
    });
    store.stopManagementWatch();
  });
});
