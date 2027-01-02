import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";
import { observe, fault, autoSelection } from "./screen.mjs";

const require = createRequire(new URL("../../../workbench/package.json", import.meta.url));
const { chromium } = require("playwright");

// Synthetic stream.py rows and a deterministic clock keep negative controls
// separate from the live xterm checks and from all installed instances.
function stream(fault, readCost = 0) {
  let time = 0, bottom = 24, top = bottom, step = 47;
  let paused = false, resumed = false;
  const trace = [], actions = [];
  const read = async () => {
    time += readCost;
    return {
      top, bottom, step, paused, renderer:fault === "N05" && resumed ? "DOM" : "WebGL",
      rows:fault === "resize" && paused ? 28 : 24, cols:80,
      text:top === 0 ? "QA-START private\nAB" : paused && top === bottom && fault !== "marker" ? "QA-PAUSED\n" : ""
    };
  };
  const wheel = async delta => {
    actions.push(delta);
    if (fault === "N01" || (fault === "N02" && !paused && delta > 0)) return;
    top = delta < 0 ? 0 : Math.min(bottom,top+5);
    if (fault === "N03" && paused && top === bottom) top--;
  };
  const key = async k => {
    actions.push(k);
    paused = k === "p";
    resumed = k === "r";
    if (paused) bottom++;
  };
  const wait = async ms => {
    assert.ok(ms <= 120);
    time += ms;
    if (paused) return;
    if (fault === "snapback" && actions.at(-1) < 0 && time > 360) top = bottom;
    if (top === bottom && !(fault === "N04" && resumed)) top++;
    bottom++;
    if (fault !== "N06") step++;
  };
  return {trace, actions, run:() => scrollEvidence(read,wheel,key,trace,wait,
    {renderer:"WebGL", now:() => time})};
}

test("T01 keeps a 120 ms cadence including read latency", async () => {
  const {run,trace} = stream(null,15);
  await run();
  assert.equal(trace[1].ms - trace[0].ms,120);
});

test("N01 detects disabled wheel within 60 attempts", async () => {
  const {run,actions} = stream("N01");
  await assert.rejects(run(), /T02/);
  assert.equal(actions.length,60);
});

test("T02 rejects new output reclaiming the reading position", async () => {
  await assert.rejects(stream("snapback").run(), /T02/);
});

test("N02 detects frozen down-scroll despite advancing live output", async () => {
  const {run,trace} = stream("N02");
  await assert.rejects(run(), /T03/);
  assert.ok(trace.at(-1).step > trace.at(-2).step);
});

test("N03 catches unreachable fixed bottom, sharing one budget and resuming on failure", async () => {
  const {run,trace,actions} = stream("N03");
  await assert.rejects(run(), /T04/);
  assert.equal(actions.at(-1),"r");
  assert.equal(trace.filter(p => p.phase === "T04" && p.delta).length,60);
});

test("T04 requires QA-PAUSED on the visible last nonempty line", async () => {
  await assert.rejects(stream("marker").run(), /T04/);
});

test("N04 detects lost follow after resume without a compensating wheel", async () => {
  const {run,actions} = stream("N04");
  await assert.rejects(run(), /T05/);
  assert.equal(actions.at(-1),"r");
});

test("T05 records a full 3s of growth with no wheel after dynamic progress and fixed return", async () => {
  const {run,trace,actions} = stream();
  await run();
  assert.deepEqual([...new Set(trace.map(p => p.phase))],["T01","T02","T03","T04","T05"]);
  const dynamic = trace.find(p => p.phase === "T03");
  assert.ok(dynamic.top > 0 && dynamic.top < dynamic.bottom);
  const last = trace.findLast(p => p.phase === "T04");
  assert.ok(last.top === last.bottom && last.end);
  const after = trace.filter(p => p.phase === "T05");
  assert.ok(after.at(-1).ms - after[0].ms >= 3000);
  assert.ok(after.every((p,i) => !p.delta && p.top === p.bottom && (!i || p.step > after[i-1].step)));
  assert.equal(actions.at(-1),"r");
  assert.ok(!JSON.stringify(trace).includes("private"));
});

test("N05 a mid-run DOM fallback cannot count as WebGL", async () => {
  const {run,trace} = stream("N05");
  await assert.rejects(run(), /renderer mismatch/);
  assert.equal(trace.at(-1).renderer,"DOM");
});

test("T04 requires a stable grid", async () => {
  await assert.rejects(stream("resize").run(), /grid changed/);
});

test("N06 detects a frozen counter even when the bottom moves", async () => {
  await assert.rejects(stream("N06").run(), /T01/);
});

test("Auto reports mount or fallback only with matching events from this launch", () => {
  const event = (action, outcome, error_code) => JSON.stringify({
    source:"ui",event:"ui_action",action,outcome,error_code
  })+"\n";
  const ok = event("renderer_mount","ok","webgl|gpu=private|soft=true");
  const fail = event("renderer_mount","error","webgl|construction_failed");
  const loss = event("renderer_context_loss","error","webgl|fallback_to_dom");
  assert.deepEqual(autoSelection("WebGL",ok), {selected:"WebGL",fallback:null});
  assert.deepEqual(autoSelection("DOM",fail), {selected:"DOM",fallback:"construction_failed"});
  assert.deepEqual(autoSelection("DOM",ok+loss), {selected:"DOM",fallback:"context_loss"});
  for (const events of ["",ok,"incomplete",ok+fail]) assert.equal(autoSelection("DOM",events),null);
  assert.equal(autoSelection("WebGL",fail),null);
});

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
    if (renderer === "DOM") {
      const rows = page.locator(".xterm-rows");
      await rows.evaluate(el => el.style.visibility = "hidden");
      assert.equal((await read()).renderer, "unknown");
      await rows.evaluate(el => el.style.visibility = "");
      const screen = page.locator(".xterm-screen");
      await screen.evaluate(el => el.append(document.createElement("canvas")));
      assert.equal((await read()).renderer, "DOM");
      await screen.evaluate(el => el.lastChild.remove());
    }
    await page.keyboard.press("ArrowDown");
    await page.waitForTimeout(100);
    assert.match((await read()).text, /DOWN/);
    await page.evaluate(() => {
      fixture.writeln("QA-START AB");
      let step = 0;
      const next = () => fixture.writeln("sid=1 pid=2 step=" + (++step) + " session=deadbeef k=0 ansi=1 private=1");
      for (let i=0; i<45; i++) next();
      const run = () => setInterval(next, 100);
      let timer = run();
      fixture.onData(data => {
        if (data === "p") {
          clearInterval(timer);
          fixture.writeln("QA-PAUSED");
        }
        if (data === "r") timer = run();
      });
    });
    await page.locator(".xterm-screen").hover();
    const wheel = delta => page.mouse.wheel(0,delta);
    const key = k => page.keyboard.press(k);
    const trace = [];
    await scrollEvidence(read,wheel,key,trace,undefined,{renderer});
    const up = trace.find(p => p.history && p.top < p.bottom);
    assert.ok(up.step >= 45);
    assert.ok(trace.every(p => p.renderer === renderer));
    assert.equal(trace.at(-1).phase,"T05");
    assert.ok(!JSON.stringify(trace).includes("deadbeef"));
    for (const phase of new Set(trace.map(p => p.phase))) {
      const points = trace.filter(p => p.phase === phase);
      const summary = p => [p.ms,p.top,p.bottom,p.step].join("/");
      t.diagnostic(renderer+" "+phase+" ms/top/bottom/step "+summary(points[0])+" -> "+summary(points.at(-1)));
    }
    await page.evaluate(() => window.addEventListener("wheel", e => {
      e.preventDefault();
      e.stopImmediatePropagation();
    }, {capture:true, passive:false}));
    await assert.rejects(scrollEvidence(read,wheel,key,[],()=>page.waitForTimeout(8)), /scroll timeout: T02/);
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
  const accepts = d => safeDiagnostic(JSON.stringify(d),base.version,"WebGL","write-error");
  assert.ok(accepts(base));
  for (const extra of [{text:"private"}, {error:"/home/test"}, {error:"refresh-error"}, {version:"older"}, {renderer:"dom"}])
    assert.ok(!accepts({...base,...extra}));
});
