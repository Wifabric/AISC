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

it.each([
  ["zh-CN", "absent", "此前没有镜像"],
  ["zh-CN", "preserved", "原镜像已保留"],
  ["zh-CN", "unknown", "请刷新镜像列表"],
  ["en-US", "absent", "no previous image"],
  ["en-US", "preserved", "original image was preserved"],
  ["en-US", "unknown", "Refresh the image list"],
] as const)("localizes %s build failures for %s", async (locale, status, expected) => {
  i18n.global.locale.value = locale;
  ipc.checkImageRebuild.mockResolvedValue({
    tag, exists: status !== "absent", image_id: status === "absent" ? "" : "sha256:old",
    running_containers: [], containers: [],
  });
  ipc.rebuildImage.mockImplementationOnce(async (_tag, _id, _cache, _task, channel) => {
    channel.onmessage({ type: "build.failed", data: {
      previous_image_status: status, message: "CLI diagnosis", error_code: "AISC_ERR_BUILD_FAILED",
    } });
    throw { code: "AISC_ERR_BUILD_FAILED", message: "镜像构建失败", technical_detail: "CLI diagnosis" };
  });
  const store = useImageRebuildStore();
  await store.open([tag]);
  const view = mount(ImageRebuildDialog, { global: { plugins: [i18n], stubs: { teleport: true } } });
  await view.get('[data-testid="confirm-image-rebuild"]').trigger("click");
  await flushPromises();
  expect(view.text()).toContain(expected);
  expect(view.get("details").attributes("open")).toBeUndefined();
  expect(view.get("details").text()).toContain("CLI diagnosis");
  if (locale === "en-US") expect(view.text()).not.toContain("镜像构建失败");
  view.unmount();
});

it("keeps temporary tag cleanup errors alongside the localized build outcome", async () => {
  ipc.checkImageRebuild.mockResolvedValue({
    tag, exists: false, image_id: "", running_containers: [], containers: [],
  });
  ipc.rebuildImage.mockImplementationOnce(async (_tag, _id, _cache, _task, channel) => {
    channel.onmessage({ type: "build.failed", data: {
      previous_image_status: "absent", message: "CLI diagnosis", error_code: "AISC_ERR_BUILD_FAILED",
    } });
    throw { code: "AISC_ERR_BUILD_FAILED", message: "镜像构建失败; 临时构建标签可能仍存在：aisc-rebuild:abc",
      cleanup_tag: "aisc-rebuild:abc",
      technical_detail: "CLI diagnosis; cleanup: unavailable" };
  });
  await useImageRebuildStore().open([tag]);
  const view = mount(ImageRebuildDialog, { global: { plugins: [i18n], stubs: { teleport: true } } });
  await view.get('[data-testid="confirm-image-rebuild"]').trigger("click");
  await flushPromises();
  expect(view.text()).toContain("no previous image");
  expect(view.text()).toContain("aisc-rebuild:abc");
  expect(view.text()).toContain("Temporary build tag");
  expect(view.text()).not.toContain("临时构建标签");
  expect(view.text()).toContain("cleanup: unavailable");
  view.unmount();
});

it("keeps the original preparation diagnosis available under a localized heading", async () => {
  ipc.checkImageRebuild.mockResolvedValue({
    tag, exists: false, image_id: "", running_containers: [], containers: [],
  });
  ipc.rebuildImage.mockImplementationOnce(async (_tag, _id, _cache, _task, channel) => {
    const message = "固定 digest 的 Node 基础镜像不可用";
    channel.onmessage({ type: "build.failed", data: {
      previous_image_status: "absent", failure_stage: "prepare", message, error_code: "AISC_ERR_BUILD_FAILED",
    } });
    throw { code: "AISC_ERR_BUILD_FAILED", message: "镜像构建失败", technical_detail: message };
  });
  await useImageRebuildStore().open([tag]);
  const view = mount(ImageRebuildDialog, { global: { plugins: [i18n], stubs: { teleport: true } } });
  await view.get('[data-testid="confirm-image-rebuild"]').trigger("click");
  await flushPromises();
  expect(view.text()).toContain("no previous image");
  expect(view.text()).toContain("Build preparation failed");
  expect(view.get("details").text()).toContain("固定 digest");
  view.unmount();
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
