import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";
import { observe, fault } from "./screen.mjs";

const require = createRequire(new URL("../../../workbench/package.json", import.meta.url));
const { chromium } = require("playwright");

for (const renderer of ["DOM", "WebGL"]) {
  test(`read active ${renderer} xterm and observe an actual key response`, async t => {
    const browser = await chromium.launch({args: ["--enable-unsafe-swiftshader"]});
    t.after(() => browser.close());
    const page = await browser.newPage();
    await page.addStyleTag({path:require.resolve("@xterm/xterm/css/xterm.css")});
    await page.addScriptTag({path:require.resolve("@xterm/xterm")});
    await page.addScriptTag({path:require.resolve("@xterm/addon-webgl")});
    await page.evaluate(mode => {
      const term = new Terminal();
      term.open(document.body);
      if (mode === "WebGL") {
        const addon = new WebglAddon.WebglAddon();
        term.loadAddon(addon);
        window.fallback = () => addon.dispose();
      }
      term.focus();
      window.fixture = term;
      term.writeln("START");
      term.onData(data => { if (data === "\x1b[B") term.write("DOWN"); });
    }, renderer);
    const session = await page.context().newCDPSession(page);
    const read = await observe(session);
    const start = await read();
    assert.equal(start.renderer, renderer);
    assert.match(start.text, /START/);
    assert.doesNotMatch(start.text, /DOWN/);
    await page.keyboard.press("ArrowDown");
    await page.waitForTimeout(100);
    assert.match((await read()).text, /DOWN/);
    await page.evaluate(() => {
      fixture.writeln("QA-START AB");
      for (let i=0; i<45; i++) fixture.writeln("output");
      window.timer = setInterval(() => fixture.writeln("moving"), 150);
    });
    await page.locator(".xterm-screen").hover();
    const wheel = delta => page.mouse.wheel(0,delta);
    const key = k => page.evaluate(k => {
      if (k === "p") {
        clearInterval(window.timer);
        fixture.writeln("QA-PAUSED");
      }
    }, k);
    const trace = [];
    await scrollEvidence(read,wheel,key,trace);
    assert.equal(trace.at(-1).phase,"static-down");
    await page.evaluate(() => window.addEventListener("wheel", e => {
      e.preventDefault();
      e.stopImmediatePropagation();
    }, {capture:true, passive:false}));
    await assert.rejects(scrollEvidence(read,wheel,key,[],()=>page.waitForTimeout(8)), /scroll timeout: start/);
    if (renderer === "WebGL") {
      await page.evaluate(() => window.fallback());
      assert.equal((await read()).renderer, "DOM");
    }
  });
}

test("injection stays on the selected view, spans rebuilds and is removable", async t => {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.addScriptTag({path:require.resolve("@xterm/xterm")});
  await page.evaluate(() => {
    window.primary = document.body.appendChild(document.createElement("div"));
    window.term = new Terminal();
    term.open(primary);
    window.other = new Terminal();
    other.open(document.body);
    term.focus();
  });
  const session = await page.context().newCDPSession(page);
  const write = () => page.evaluate(() => {
    other.write("outside");
    term.write("inside");
  });
  await fault(session, "once");
  await assert.rejects(write(), /test fault/);
  await write();
  assert.equal(await fault(session, "clear"), 1);
  await fault(session, "repeat");
  await assert.rejects(write(), /test fault/);
  await page.evaluate(() => {
    term.dispose();
    window.term = new Terminal();
    term.open(primary);
  });
  await assert.rejects(write(), /test fault/);
  assert.equal(await fault(session, "clear"), 2);
  await write();
  await page.waitForTimeout(100);
  assert.match(await page.evaluate(() => other.buffer.active.getLine(0).translateToString(true)), /outside/);
});

import {sample, safeDiagnostic, scrollEvidence} from "./auto-recovery.mjs";

test("stream records only the most recent complete counter line", () => {
  const line = "sid=1 pid=2 step=7 session=deadbeef k=3 ansi=1 private=1";
  const point = sample({text:"private token\n" + line + "\n" + line.replace("step=7","step=8"),renderer:"DOM"});
  assert.equal(point.step,8);
  assert.equal(point.keys,3);
  assert.equal(sample({text:line.replace("deadbeef","unknown")}),null);
  assert.ok(!JSON.stringify(point).includes("token"));
});

test("diagnostics have an exact schema and candidate identity", () => {
  const base = {version:"2.2.2-preview.6", renderer:"webgl", error:"write-error"};
  const accepts = d => safeDiagnostic(JSON.stringify(d),base.version,"WebGL");
  assert.ok(accepts(base));
  for (const extra of [{text:"private"}, {error:"/home/test"}, {version:"older"}, {renderer:"dom"}])
    assert.ok(!accepts({...base,...extra}));
});
