import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { createPinia, setActivePinia } from "pinia";
import { mount } from "@vue/test-utils";
import { clearMocks, mockIPC } from "@tauri-apps/api/mocks";
import { it, expect, vi } from "vitest";
import { i18n } from "../../../i18n";
import { useRuntimeStore } from "../../../stores/runtime";
import ToastHost from "../../../components/ToastHost.vue";
import ModelRoutingQuestions from "../ModelRoutingQuestions.vue";

// The native WebView bridge is unavailable in jsdom. Forward invoke arguments
// through the CLI used by cc_switch_routing, keeping both polls live.
it.skipIf(process.env.AISC_FAILOVER_DOCKER !== "1").each(["routing", "aggregate"])(
  "displays one real %s container fallback for three seconds", async (mode) => {
    const root = resolve(process.cwd(), "..");
    const id = randomUUID();
    const temp = mkdtempSync(resolve(tmpdir(), "aisc-toast-"));
    const workspace = resolve(temp, "workspace");
    mkdirSync(workspace);
    const docker = (...args: string[]) => execFileSync("docker", args, { encoding: "utf8", timeout: 30000 });
    const container = docker("run", "--rm", "-d", "--network", "none", "--label", "io.aisc.runtime-id=" + id,
      "-v", resolve(root, "container") + ":/src/container:ro", "-v", resolve(root, "tests") + ":/src/tests:ro",
      "-e", "AISC_TEST_MODE=" + mode, "-e", "CC_SWITCH_CONFIG_DIR=/tmp/notice", "-e", "CLAUDE_CONFIG_DIR=/tmp/claude",
      "aisc-dev-test:local", "exec sleep 90").trim();
    try {
      docker("exec", container, "bash", "-ec",
        "cp /src/container/aisc-cc-provider /usr/local/bin/ && chmod +x /usr/local/bin/aisc-cc-provider && " +
        "cp /src/container/lib/*.py /usr/local/bin/lib/ && " +
        "AISC_FAILOVER_DOCKER=1 pytest -p no:cacheprovider -q /src/tests/test_model_routes.py::test_workbench_notice_source");
      let polls = 0;
      mockIPC((cmd, raw) => {
        if (cmd !== "cc_switch_routing") throw new Error(cmd);
        const args = raw as {runtimeId: string; workspace: string; agent: string; request: object};
        const out = execFileSync(process.platform === "win32" ? "python" : "python3", [
          "-m", "aisc", "cc-switch", "routing", "--runtime-id", args.runtimeId,
          "--agent", args.agent, "--workspace", args.workspace, "--format", "json",
        ], { cwd: root, encoding: "utf8", input: JSON.stringify(args.request), timeout: 15000,
          env: { ...process.env, PYTHONPATH: resolve(root, "src"), AISC_DATA_ROOT: resolve(temp, "data") } });
        polls++;
        return JSON.parse(out).data;
      });
      setActivePinia(createPinia());
      i18n.global.locale.value = "zh-CN";
      const s = useRuntimeStore();
      s.workspace = workspace;
      s.runtimeId = id;
      s.runtimeState = "running";
      s.tabs = [{ tabId: "tab", agent: "codex", title: "test", sessionId: "test", sessionState: "running",
        exit: null, savedTabId: null, activePaneId: "p", tree: { kind: "pane", paneId: "p", sessionType: "codex" },
        panes: { p: { sessionId: "test", sessionState: "running", exit: null } } }];
      vi.useFakeTimers();
      const host = mount(ToastHost, { global: { plugins: [i18n] } });
      const questions = mount(ModelRoutingQuestions, { global: { plugins: [i18n] } });
      try {
        await vi.advanceTimersByTimeAsync(1);
        expect(document.querySelector(".toast-host [role=status]")?.textContent).toContain("已自动切换到备用供应商");
        expect(questions.find("button").exists()).toBe(false);
        await vi.advanceTimersByTimeAsync(3000);
        expect(document.querySelector(".toast-host [role=status]")).toBeNull();
        await vi.advanceTimersByTimeAsync(1000);
        expect(polls).toBe(2);
        expect(document.querySelector(".toast-host [role=status]")).toBeNull();
      } finally {
        questions.unmount();
        host.unmount();
      }
    } finally {
      vi.useRealTimers();
      clearMocks();
      docker("rm", "-f", container);
      rmSync(temp, { recursive: true, force: true });
    }
  }, 90000);
