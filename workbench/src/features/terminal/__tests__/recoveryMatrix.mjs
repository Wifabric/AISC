import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { fault, observe } from "../../../../../scripts/acceptance/desktop/screen.mjs";
import { sample } from "../../../../../scripts/acceptance/desktop/auto-recovery.mjs";

// Only the standalone stream fixture crosses this boundary. No project checkout,
// network, workspace, shell history or credentials are available to the child.
async function withPty(page, sessionId, run) {
  const fixture = fileURLToPath(new URL("../../../../../scripts/acceptance/desktop/stream.py", import.meta.url));
  const task = spawn("docker", [
    "run", "--rm", "-i", "--network", "none", "--pull", "never",
    "-v", fixture + ":/stream.py:ro", "-e", "AISC_TERMINAL_SESSION_ID=" + sessionId,
    "--entrypoint", "timeout", "super-claude:latest", "120", "python3", "-c",
    'import os, pty, sys; sys.exit(os.waitstatus_to_exitcode(pty.spawn(["python3", "-B", "/stream.py"])))',
  ], {stdio:["pipe", "pipe", "inherit"]});
  const closed = once(task, "close");
  try {
    const pump = async () => {
      for await (const chunk of task.stdout)
        await page.evaluate(data => window.output(data), chunk.toString("ascii"));
    };
    await page.exposeFunction("sendToPty", bytes => task.stdin.write(Buffer.from(bytes)));
    const output = pump();
    try {
      await Promise.race([run(), output.then(() => assert.fail("PTY exited before recovery"))]);
    } finally {
      task.stdin.end("q");
      await output;
    }
  } finally {
    assert.deepEqual(await closed, [0, null]);
  }
}

export async function recoveryMatrix(page, url, renderer, pty = false) {
  const sessionId = randomUUID();
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(url + "?" + new URLSearchParams({
    locale: "en-US", stream: pty ? "pty" : "counter", renderer, sessionId,
  }));
  const session = await page.context().newCDPSession(page);
  const marker = pty ? createHash("sha256").update(sessionId).digest("hex").slice(0, 8) : "deadbeef";
  const run = () => exercise(page, session, renderer, marker);
  try {
    if (pty) await withPty(page, sessionId, run);
    else await run();
    assert.deepEqual(await page.evaluate(() => window.actions), ["copy"]);
    assert.deepEqual(await page.evaluate(() => window.losses),
      renderer === "WebGL" ? [["error", "webgl|fallback_to_dom"]] : []);
    assert.deepEqual(await page.evaluate(() => window.replies), ["\x1b[8;0$y", "\x1b[?1007;0$y", "k"]);
    assert.deepEqual(errors, []);
  } finally {
    await fault(session, "clear");
    await session.detach();
  }
}

async function exercise(page, session, renderer, marker) {
  const input = page.locator(".xterm-helper-textarea");
  const alert = page.locator(".display-failure");
  async function checkpoint(previous, expected = renderer) {
    await input.focus();
    const read = await observe(session);
    let first;
    for (let i=0; i<40; i++) {
      const view = await read();
      const point = sample(view);
      if (point && point.ansi && point.private && point.step > (previous?.step ?? -1)) {
        assert.equal(point.renderer, expected);
        assert.equal(point.ansi, 1);
        assert.equal(point.private, 1);
        assert.equal(point.session, marker);
        if (previous) {
          for (const field of ["sid", "pid", "session"]) assert.equal(point[field], previous[field]);
        }
        assert.equal(await alert.count(), 0);
        first ??= point.step;
        if (point.step > first) return point;
      }
      await page.waitForTimeout(100);
    }
    assert.fail(renderer + " counter failed to advance");
  }
  const initial = await checkpoint();
  const view = await input.elementHandle();
  await fault(session, "once");
  await view.waitForElementState("hidden");
  assert.equal(await fault(session, "clear"), 1);
  const auto = await checkpoint(initial);
  console.log(renderer, "F01", initial.step, auto.step);
  assert.equal(auto.keys, 0);
  await page.keyboard.press("k");
  const keyed = await checkpoint(auto);
  assert.equal(keyed.keys, 1);
  console.log(renderer, "F09", auto.step, keyed.step, "keys", keyed.keys);
  async function manual(previous, id, reason) {
    const start = performance.now();
    await alert.waitFor({timeout:reason === "write-timeout" ? 25000 : 5000});
    const elapsed = Math.round(performance.now() - start);
    assert.match(await alert.innerText(), /Terminal display recovery failed/);
    assert.equal(await page.locator("[data-display-failure]").getAttribute("data-display-failure"), reason);
    if (reason === "write-error") {
      await alert.getByRole("button", {name:"Copy diagnostics"}).click();
      await page.waitForFunction(() => window.actions.includes("copy"));
      assert.equal(await page.evaluate(() => window.diagnosticOK), true);
      console.log(renderer, "F11", "clipboard boundary OK");
    }
    const reload = alert.getByRole("button", {name:"Reload terminal"});
    await reload.click({trial:true});
    // The task continues while the error is visible. A new chunk must not
    // restart the retry loop or dismiss the manual recovery controls.
    const chunks = await page.evaluate(() => window.chunks);
    await page.waitForFunction(n => window.chunks >= n + 5, chunks);
    assert.equal(await alert.isVisible(), true);
    const hits = await fault(session, "clear");
    assert.equal(hits, 2);
    await reload.click();
    await alert.waitFor({state:"detached"});
    const next = await checkpoint(previous);
    console.log(renderer, id, reason, hits, "hits", elapsed, "ms", "F07", previous.step, next.step);
    return next;
  }
  await fault(session, "repeat");
  const recovered = await manual(keyed, "F02", "write-error");
  const beforeRefresh = await input.elementHandle();
  await fault(session, "refresh");
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await beforeRefresh.waitForElementState("hidden");
  assert.equal(await fault(session, "clear"), 1);
  const refreshed = await checkpoint(recovered);
  console.log(renderer, "F04", recovered.step, refreshed.step);
  await fault(session, "rebuild");
  const rebuilt = await manual(refreshed, "F05", "rebuild-error");
  await fault(session, "timeout");
  const timed = await manual(rebuilt, "F03", "write-timeout");
  assert.equal(timed.keys, 1);
  if (renderer === "WebGL") {
    const lost = await page.locator(".xterm-screen").evaluate(screen => {
      for (const canvas of screen.querySelectorAll(":scope > canvas")) {
        const gl = canvas.getContext("webgl2");
        if (!gl?.getParameter(gl.CURRENT_PROGRAM)) continue;
        gl.getExtension("WEBGL_lose_context").loseContext();
        return gl.isContextLost();
      }
      return false;
    });
    assert.equal(lost, true);
    await page.locator(".xterm-rows > div").first().waitFor({state:"visible"});
    const fallback = await checkpoint(timed, "DOM");
    console.log(renderer, "F06 DOM", timed.step, fallback.step);
  }
}
