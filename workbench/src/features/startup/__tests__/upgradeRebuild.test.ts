import { beforeEach, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { mount, flushPromises } from "@vue/test-utils";
import { i18n } from "../../../i18n";
import { useImageRebuildStore } from "../../../stores/imageRebuild";
import ImageRebuildDialog from "../ImageRebuildDialog.vue";

const ipc = vi.hoisted(() => ({
  installerHandoff: vi.fn(), checkImageRebuild: vi.fn(), rebuildImage: vi.fn(),
}));
vi.mock("../../../lib/ipc", () => ipc);
vi.mock("@tauri-apps/api/core", () => ({ Channel: class {} }));

const tag = "super-claude:latest";
beforeEach(() => {
  setActivePinia(createPinia());
  vi.resetAllMocks();
  i18n.global.locale.value = "en-US";
  ipc.installerHandoff.mockResolvedValue({ installerSource: "nsis", dockerHint: "rebuild_pending" });
});

it("offers a guarded retry for the existing old tag, reports failure, then allows a fresh confirmation", async () => {
  ipc.checkImageRebuild.mockResolvedValue({
    tag, exists: true, image_id: "sha256:old", running_containers: [], containers: [],
  });
  ipc.rebuildImage.mockRejectedValueOnce({ code: "AISC_ERR_BUILD_FAILED", message: "Build interrupted" })
    .mockImplementationOnce(async (_tag, _id, _cache, _task, channel) => {
      channel.onmessage({ type: "build.complete", data: { new_image_id: "sha256:new", old_image_action: "removed" } });
    });
  const store = useImageRebuildStore();
  await store.offerUpgradeRetry();
  const view = mount(ImageRebuildDialog, { global: { plugins: [i18n], stubs: { teleport: true } } });
  expect(view.text()).toContain("Workbench installed successfully");
  expect(view.text()).toContain("sha256:old");
  expect(ipc.rebuildImage).not.toHaveBeenCalled();
  const confirm = () => view.get('[data-testid="confirm-image-rebuild"]').trigger("click");
  await confirm();
  await flushPromises();
  expect(ipc.rebuildImage.mock.calls[0]!.slice(0, 3)).toEqual([tag, "sha256:old", true]);
  expect(view.text()).toContain("Build interrupted");
  await view.findAll("button").find(b => b.text() === "Check again")!.trigger("click");
  await flushPromises();
  expect(ipc.checkImageRebuild).toHaveBeenCalledTimes(2);
  await confirm();
  await flushPromises();
  expect(view.text()).toContain("sha256:new");
  expect(view.text()).not.toContain("Build interrupted");
  view.unmount();
});

it("keeps the retry available while Docker is down and never builds automatically", async () => {
  ipc.checkImageRebuild.mockRejectedValueOnce({ message: "Docker unavailable" });
  const store = useImageRebuildStore();
  await store.offerUpgradeRetry();
  const view = mount(ImageRebuildDialog, { global: { plugins: [i18n], stubs: { teleport: true } } });
  expect(view.text()).toContain("Docker unavailable");
  expect(view.get('[data-testid="confirm-image-rebuild"]').attributes("disabled")).toBeDefined();
  store.close();
  expect(ipc.rebuildImage).not.toHaveBeenCalled();
  view.unmount();
});

it("leaves fresh installs and completed rebuilds alone", async () => {
  const store = useImageRebuildStore();
  for (const dockerHint of ["installer_checked", "rebuild_complete"]) {
    ipc.installerHandoff.mockResolvedValueOnce({ installerSource: "nsis", dockerHint });
    await store.offerUpgradeRetry();
    expect(store.visible).toBe(false);
  }
  expect(ipc.checkImageRebuild).not.toHaveBeenCalled();
});
