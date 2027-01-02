import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { fault, observe } from "../../../../../scripts/acceptance/desktop/screen.mjs";

async function until(page, read, predicate) {
  for (let i=0; i<50; i++) {
    const view = await read();
    if (predicate(view)) return view;
    await page.waitForTimeout(80);
  }
  assert.fail("expected terminal output or scroll position was not observed");
}

async function listeners(session, expression, types) {
  const {result} = await session.send("Runtime.evaluate", {expression});
  const {listeners} = await session.send("DOMDebugger.getEventListeners", {objectId:result.objectId});
  return listeners.filter(l => types.includes(l.type)).length;
}

// Run the Linux control in a disposable PTY. No mounts, network or host data.
async function linuxExit(page, read) {
  const program = `
import os, pty, sys
for expected in (0, 7):
    status = pty.spawn(["bash", "--norc", "-c", "exit " + str(expected)])
    if os.waitstatus_to_exitcode(status) != expected:
        sys.exit(1)
child = """
import signal, sys
for n in range(1, 40001):
    print("中文", n)
print("END=42", flush=True)
try:
    signal.pause()
except KeyboardInterrupt:
    sys.exit(130)
"""
sys.exit(os.waitstatus_to_exitcode(pty.spawn(["python3", "-c", child])))
`;
  const task = spawn("docker", [
    "run", "--rm", "-i", "--network", "none", "--pull", "never",
    "--entrypoint", "timeout", "super-claude:latest", "30", "python3", "-c", program,
  ], {stdio:["pipe", "pipe", "inherit"]});
  const closed = once(task, "close");
  const chunks = [];
  let tail = "", sent = false;
  try {
    await page.exposeFunction("sendInterrupt", bytes => task.stdin.write(Buffer.from(bytes)));
    for await (const chunk of task.stdout) {
      chunks.push(chunk);
      await page.evaluate(data => window.exitOutput(data), chunk.toString("base64"));
      tail = tail.slice(-8) + chunk.toString("ascii");
      if (!sent && tail.includes("END=42")) {
        await until(page, read, v => v.text.includes("中文 40000") && v.text.includes("END=42"));
        await page.keyboard.press("Control+c");
        sent = true;
      }
    }
    assert.ok(sent);
    const lines = Buffer.concat(chunks).toString("utf8").split("\r\n");
    assert.ok(lines.length >= 40001 && lines[40000] === "END=42");
    assert.ok(lines.slice(0, 40000).every((line, i) => line === "中文 " + (i + 1)));
    const [code, signal] = await closed;
    assert.equal(signal, null);
    console.log("Linux PTY 40000 lines, exit codes 0, 7, Ctrl+C", code);
    return code;
  } finally {
    task.stdin.end();
    await closed;
  }
}

export async function recoveryTabs(page, url, renderer, pty = false) {
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(url + "?renderer=" + renderer);
  const session = await page.context().newCDPSession(page);
  const side = await page.context().newCDPSession(page);
  const tab = name => page.locator('[data-name="' + name + '"]');
  // A leaving workspace can still have buttons in the tab bar during its transition.
  const select = async name => {
    const panel = tab(name);
    const id = await panel.getAttribute("data-tab");
    await page.locator(`.tab[data-tab-id="${id}"] .tab-main`).click();
    await panel.waitFor({state:"visible"});
  };
  const target = tab("target").locator(".xterm-helper-textarea");
  const left = tab("split").locator(".pane").first();
  const right = tab("split").locator(".pane").last();
  const tick = () => page.evaluate(() => window.tick());
  try {
    await target.focus();
    const original = await target.elementHandle();
    await fault(session, "once");
    await select("split");
    await right.click();
    await right.locator("textarea").focus();
    const readRight = await observe(side);
    await tick();
    const start = await until(page, readRight, v => v.text.includes("right-1"));
    assert.equal(start.renderer, renderer);
    assert.equal(await fault(session, "clear"), 1);
    assert.equal(await original.evaluate(el => el.isConnected), false);
    assert.equal(await right.locator("textarea:focus").count(), 1);
    await page.keyboard.press("s");
    await tick();
    await until(page, readRight, v => v.text.includes("right-2 keys=1"));
    await select("target");
    await target.focus();
    await until(page, await observe(session), v => v.renderer === renderer && v.text.includes("target-2"));
    console.log(renderer, "F10 background recovery", "split input OK");
    await select("split");
    await right.click();
    await until(page, readRight, v => v.bottom > 30);
    await page.mouse.wheel(0, -450);
    const history = await until(page, readRight, v => v.top < v.bottom - 2);
    await left.click();
    await left.locator("textarea").focus();
    const oldLeft = await left.locator("textarea").elementHandle();
    await fault(session, "once");
    await tick();
    await oldLeft.waitForElementState("hidden");
    assert.equal(await fault(session, "clear"), 1);
    await left.locator("textarea:focus").waitFor({state:"attached"});
    const readLeft = await observe(session);
    await until(page, readLeft, v => v.renderer === renderer && v.text.includes("left-3"));
    const after = await until(page, readRight, v => v.bottom > history.bottom);
    assert.equal(after.top, history.top);
    assert.ok(after.text === history.text);
    console.log(renderer, "F10 split", history.top, after.top, "bottom", history.bottom, after.bottom);

    await select("target");
    await target.focus();
    await fault(session, "repeat");
    await tick();
    const alert = tab("target").locator(".display-failure");
    await alert.getByRole("button", {name:"Close tab"}).click();
    await tab("target").waitFor({state:"detached"});
    assert.equal(await fault(session, "clear"), 2);
    assert.deepEqual(await page.evaluate(() => window.closedSessions), ["target"]);
    await tick();
    await left.locator("textarea").focus();
    await until(page, await observe(session), v => v.text.includes("left-5"));
    const kept = await until(page, readRight, v => v.bottom >= after.bottom + 2);
    assert.equal(kept.top, history.top);
    assert.ok(kept.text === history.text);
    console.log(renderer, "F08 target only", "scroll", kept.top, "bottom", kept.bottom);

    await page.evaluate(() => window.activate("other"));
    const other = tab("other").locator("textarea");
    await other.focus();
    const readOther = await observe(session);
    await until(page, readOther, v => v.renderer === renderer && v.text.includes("other-5"));
    await page.keyboard.press("b");
    await tick();
    await until(page, readOther, v => v.text.includes("other-6 keys=1"));
    await page.evaluate(() => window.activate("main"));
    await left.locator("textarea").focus();
    await until(page, await observe(session), v => v.text.includes("left-6 keys=0"));
    assert.equal(await page.evaluate(() => window.opened), 4);
    console.log(renderer, "F10 workspace round trip OK");

    await page.evaluate(() => window.prepareExit());
    const retained = tab("retained").locator("textarea");
    await retained.focus();
    const read = await observe(session);
    if (pty) {
      const status = await linuxExit(page, read);
      assert.equal(status, 130);
      await page.evaluate(code => window.finishExit(code), status);
    } else {
      await page.evaluate(() => window.exitOutput(btoa("END=42\r\n")));
      await until(page, read, v => v.text.includes("END=42"));
      await page.evaluate(() => window.finishExit(130));
    }
    const ended = v => v.text.includes("END=42") && v.text.includes("[Session exited: process_exit, code 130]");
    await until(page, read, ended);
    await select("split");
    await select("retained");
    await retained.focus();
    await until(page, await observe(session), ended);
    assert.equal(await page.evaluate(() => window.opened), 6);
    assert.equal(await page.locator(".tab.exited.active").count(), 1);
    console.log(renderer, "F10 retained exit", 130);

    const count = async () => [
      await listeners(session, "window", ["resize", "focus"]),
      await listeners(session, "document", ["visibilitychange"]),
    ];
    const beforeUnmount = await count();
    assert.ok(beforeUnmount[0] >= 4 && beforeUnmount[1] >= 2);
    assert.equal(await page.locator("[data-display-failure]:not([data-display-failure=''])").count(), 0);
    assert.equal(await page.evaluate(() => window.unmount()), true);
    assert.equal(await page.locator(".xterm").count(), 0);
    assert.deepEqual(await count(), [0, 0]);
    assert.equal(await page.evaluate(() => "__qaRestore" in window), false);
    console.log(renderer, "F12 listeners", beforeUnmount, "to zero");
    assert.deepEqual(errors, []);
  } finally {
    await fault(session, "clear");
    await side.detach();
    await session.detach();
  }
}
