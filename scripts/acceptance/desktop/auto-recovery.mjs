// This runs only against the temporary workspace started by run.py.
import {execFileSync} from "node:child_process";
import {join} from "node:path";
import {writeFileSync} from "node:fs";
import {setTimeout as pause} from "node:timers/promises";
import {observe, fault} from "./screen.mjs";

export function sample(view) {
  const rows = view.text.matchAll(/sid=(\d+) pid=(\d+) step=(\d+) session=([a-f0-9]{8}) k=(\d+) ansi=(\d+) private=(\d+)/g);
  const row = [...rows].at(-1);
  if (!row) return null;
  const [, sid, pid, step, session, keys, ansi, priv] = row;
  return {sid, pid, session, step:+step, keys:+keys, ansi:+ansi, private:+priv, renderer:view.renderer};
}

export function safeDiagnostic(raw, version, renderer) {
  try {
    const d = JSON.parse(raw);
    return Object.keys(d).sort().join() === "error,renderer,version" &&
      d.version === version && d.renderer === renderer.toLowerCase() &&
      ["write-error", "write-timeout", "refresh-error", "rebuild-error"].includes(d.error);
  } catch { return false; }
}

// The marker comes from the isolated stream fixture, never from the system clipboard.
export async function scrollEvidence(read, wheel, key, trace, wait=pause) {
  async function seek(phase, delta, reached) {
    const deadline = Date.now()+8000;
    for (let n=0; n<60 && Date.now()<deadline; n++) {
      await wheel(delta);
      await wait(120);
      const view = await read();
      trace.push({phase, top:view.top, bottom:view.bottom});
      if (reached(view)) return view;
    }
    throw Error("scroll timeout: "+phase);
  }
  const up = await seek("start", -8000, v => v.top < v.bottom &&
    v.text.includes("QA-START") && v.text.includes("AB"));
  await seek("moving", 8000, v => v.top > up.top && v.bottom > up.bottom);
  await key("p");
  try {
    await seek("pause", 8000, v => v.text.includes("QA-PAUSED"));
    const anchor = await seek("static-up", -8000, v => v.top < v.bottom);
    await seek("static-down", 8000, v => v.top === anchor.bottom &&
      v.bottom === anchor.bottom && v.text.includes("QA-PAUSED"));
  } finally {
    await key("r");
  }
}

export async function exercise(page, session, out, renderer, clipboard) {
  const report = {clipboard:"NOT RUN", samples:[]}, hits = {};
  const input = page.locator(".xterm-helper-textarea:visible").last();
  const buttons = page.locator(".display-failure:visible button");
  const snap = name => page.screenshot({path:join(out, name + ".png")});
  const key = k => page.keyboard.press(k);
  async function start() {
    await input.focus();
    await page.keyboard.type("python3 -B /root/app/stream.py");
    await key("Enter");
    await pause(1200);
  }
  async function checkpoint(name, keys, end=false) {
    await input.focus();
    const read = await observe(session);
    for (let count=0; count<30; count++) {
      const view = await read();
      const point = sample(view);
      if (point && point.keys === keys && point.ansi === 1 && point.private === 1 &&
          point.renderer === renderer && (!end || view.text.includes("QA-END"))) {
        const prior = report.samples.at(-1);
        if (prior && (["sid","pid","session"].some(k => prior[k] !== point[k]) ||
            point.step < prior.step || (!end && point.step === prior.step))) throw Error("discontinuous task");
        report.samples.push({name,...point});
        await snap(name);
        return;
      }
      await pause(200);
    }
    throw Error("stream checkpoint");
  }
  try {
    await start();
    await key("k");
    await checkpoint("start", 1);
    const read = await observe(session);
    for (let i=0; i<50 && (await read()).bottom < 10; i++) await pause(200);
    await page.locator(".xterm-screen:visible").last().hover();
    report.scrollTrace = [];
    await scrollEvidence(read, delta => page.mouse.wheel(0, delta), key, report.scrollTrace);
    report.scroll = report.bottom = true;
    await snap("scroll");
    report.scales = [];
    for (const factor of [1.2, 1]) {
      await session.send("Emulation.setPageScaleFactor", {pageScaleFactor:factor});
      await pause(400);
      report.scales.push(await page.evaluate(() => visualViewport.scale));
      await snap("scale"+factor);
    }
    await fault(session, "once");
    await pause(2800);
    hits.once = await fault(session, "clear");
    await checkpoint("auto", 1);
    await key("k");
    await checkpoint("repeatBefore", 2);
    await fault(session, "repeat");
    await pause(16500);
    await snap("repeat");
    if (await buttons.count() !== 3) throw Error("recovery controls");
    if (clipboard) {
      if (process.env.AISC_DISPOSABLE_GUEST !== "YES") throw Error("disposable guest required");
      const get = cmd => execFileSync("pwsh", ["-NoProfile", "-Command", cmd], {encoding:"utf8",stdio:["ignore","pipe","ignore"]});
      get("Set-Clipboard -Value 'aisc-test'");
      await buttons.nth(1).click();
      await pause(1000);
      const version = process.env.AISC_TEST_VERSION;
      report.clipboard = safeDiagnostic(get("Get-Clipboard -Raw"), version, renderer) ? "PASS" : "FAIL";
    }
    hits.repeat = await fault(session, "clear");
    await buttons.first().click();
    await pause(1300);
    await input.focus();
    await key("k");
    await checkpoint("manual", 3);
    await key("q");
    await checkpoint("end", 3, true);
    report.ended = true;
    await start();
    await fault(session, "repeat");
    await pause(15500);
    await snap("closeBefore");
    const terms = page.locator(".xterm");
    const before = await terms.count();
    await buttons.nth(2).click();
    await pause(1000);
    hits.close = await fault(session, "clear");
    report.closed = before > 1 && await terms.count() === before-1 && await buttons.count() === 0;
    await snap("closed");
    if (!report.closed || !report.bottom || !report.scroll || report.clipboard === "FAIL" ||
        report.scales.some((s,i) => Math.abs(s-[1.2,1][i]) > 0.02)) throw Error("interaction evidence");
    return hits;
  } finally {
    await fault(session, "clear");
    writeFileSync(join(out,"exercise.json"), JSON.stringify(report,null,2));
  }
}
