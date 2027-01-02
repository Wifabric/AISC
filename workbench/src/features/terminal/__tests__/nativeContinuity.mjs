import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { once } from "node:events";
import { fault, observe } from "../../../../../scripts/acceptance/desktop/screen.mjs";
import { chromium } from "playwright";
import { createServer } from "vite";

const isolation = process.argv.includes("--isolation");
const exchange = process.argv.includes("--exchange-keys");
function bridge(page, workspace, credentialOwner) {
  const root = resolve("..");
  const bundle = process.env.AISC_RESUME_BUNDLE;
  assert.ok(bundle, "set AISC_RESUME_BUNDLE to the Linux x64 bundle downloads");
  const docker = spawn("docker", ["run", "-i", "--rm", "--pull", "never", "--network", "none",
    "--platform", "linux/amd64", "--add-host", "api.anthropic.com:127.0.0.1",
    "--add-host", "chatgpt.com:127.0.0.1", "--add-host", "api.openai.com:127.0.0.1",
    "-v", bundle + ":/bundle:ro", "-v", root + "/container:/product:ro",
    "-v", root + "/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro",
    "-v", root + "/container/lib:/usr/local/bin/lib:ro",
    "-v", root + "/tests/integration/docker:/tests:ro", "-v", root + "/config/versions.env:/versions.env:ro",
    "--entrypoint", "python3", "super-claude:latest", "-u", "/tests/native_continuity.py", workspace, exchange ? credentialOwner : workspace]);
  const closed = once(docker, "close");
  const pending = new Map();
  const runtime = Promise.withResolvers();
  let next = 0;
  docker.stderr.on("data", chunk => { if (/Error|Traceback/.test(String(chunk))) console.error(String(chunk)); });
  createInterface({input:docker.stdout}).on("line", line => {
    if (!line.startsWith("RESULT ")) return;
    const data = JSON.parse(line.slice(7));
    if (data.runtime) runtime.resolve(data.runtime);
    else if (data.event) page.evaluate(msg => window.deliver(msg), data).catch(error => {
      if (!page.isClosed()) errors.push(error.message);
    });
    else {
      pending.get(data.id).resolve(data.result);
      pending.delete(data.id);
    }
  });
  closed.then(() => {
    const err = Error("container exited");
    runtime.reject(err);
    for (const p of pending.values()) p.reject(err);
  });
  return {
    async request(cmd, args) {
      if (docker.exitCode !== null) throw Error("container exited");
      if (cmd === "runtime") return runtime.promise;
      const id = ++next;
      pending.set(id, Promise.withResolvers());
      docker.stdin.write(JSON.stringify({cmd, id, ...args}) + "\n");
      return pending.get(id).promise;
    },
    async stop() {
      docker.stdin.end();
      const [code] = await closed;
      assert.equal(code, 0);
    },
  };
}

const server = await createServer({ server: { host: "127.0.0.1", port: 0, strictPort:false, hmr: false } });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1360, height: 980 } });
const errors = [];
page.on("pageerror", error => { errors.push(error.message); console.error(error); });
const main = bridge(page, "main", "other");
const other = bridge(page, "other", "main");
const owners = new Map();
const reports = new Map([[main,[]],[other,[]]]);
const report = (which=main) => which.request("live_session_conversations");
const pane = name => page.evaluate(n => window.pane(n), name);
const until = async (read, ok, label) => {
  for (let i=0; i<140; i++) {
    const value = await read();
    if (ok(value)) return value;
    await page.waitForTimeout(200);
  }
  throw Error("timeout: " + label);
};
const native = async (name, idle=true) => {
  const {sessionId} = await pane(name);
  const read = async () => (await report(owners.get(sessionId))).sessions.find(row => row.session_id === sessionId);
  const row = await until(read, r => r?.state === "running" && r.pid && (!idle || (r.native_idle && r.conversation_id)), name);
  return [sessionId,row.pid,row.conversation_id];
};
const ids = {};
const tab = name => page.locator('.tab[data-tab-id="' + ids[name].tabId + '"]');
const panel = name => page.locator('[data-tab="' + ids[name].tabId + '"] .pane').nth(name==="bash"?1:0);
const screen = name => panel(name).locator(".xterm-rows");
const see = (name, pattern) => screen(name).getByText(pattern).first().waitFor();
async function focus(name) {
  await tab(name).locator(".tab-main").click();
  await panel(name).click();
  await panel(name).locator("textarea").focus();
}
async function send(name, text) {
  await focus(name);
  await page.waitForTimeout(450);
  await page.keyboard.type(text);
  await page.waitForTimeout(650);
  await page.keyboard.press("Enter");
}
const ready = new Set();
async function turn(name, number, node="a") {
  console.log(name, number, node);
  await focus(name);
  const sid = (await pane(name)).sessionId;
  if (!ready.has(sid)) {
    await see(name, /for shortcuts|bypass permissions on/);
    ready.add(sid);
  }
  await send(name, "tangerine" + number);
  const owner = owners.get(sid);
  const expected = reports.get(owner);
  expected.push([name.toLowerCase().includes("codex")?"codex":"claude",node,number]);
  await until(() => report(owner), r => r.arrivals.length >= expected.length, "arrival " + number);
  assert.deepEqual((await report(owner)).arrivals, expected);
  if (number % 10 === 9) return;
  await see(name, "REPLY" + number);
  if (number % 10 === 1) await see(name, "中文LINE200");
  return native(name);
}
const dialogs = () => page.evaluate(() => window.dialogs);
const writes = () => page.evaluate(() => window.writes);
const opens = () => page.evaluate(() => window.opens.length);
async function clickProvider(node) {
  const name = node === "official" ? /^(?!\s*[ab]\s*$).+/ : new RegExp("^\\s*"+node+"\\s*$");
  const card = page.locator(".card").filter({has:page.locator(".name",{hasText:name})});
  await card.locator("button.start").click();
}
async function interrupt(name, number, original) {
  await turn(name,number);
  const row = report => report.sessions.find(s => s.session_id === original[0]);
  await until(report, r => !row(r).native_idle, "busy " + name);
  const count = (await dialogs()).length;
  const before = await writes();
  await clickProvider("official");
  const messages = await until(dialogs, list => list.length>count, "busy warning");
  assert.match(messages[count],/Wait for every .* Current provider is a/);
  assert.deepEqual(await writes(),before);
  assert.equal((await page.locator(".card.current .name").textContent()).trim(),"a");
  await focus(name);
  await page.keyboard.press("Control+c");
  await until(report, r => r.cancelled.includes(number), "interrupt " + name);
  console.log(name,"interrupted");
}
async function change(node, count) {
  const before = (await dialogs()).length;
  await clickProvider(node);
  const current = async () => (await page.locator(".card.current .name").textContent()).trim();
  const active = await until(current, n => node === "official" ? !["a","b"].includes(n) : n === node, "active " + node);
  await page.locator(".card.current button.start:enabled").waitFor();
  const messages = (await dialogs()).slice(before);
  if (count) assert.match(messages[0], new RegExp("resume " + count + " conversations in place"));
  else assert.deepEqual(messages,[]);
  console.log("provider",active,"reconnecting",count);
  return messages;
}
async function display(name,number,original) {
  await focus(name);
  const term = await panel(name).locator("textarea").elementHandle();
  const session = await page.context().newCDPSession(page);
  try {
    assert.equal((await (await observe(session))()).renderer,"DOM");
    await fault(session,"once");
    const count = await opens();
    assert.deepEqual(await turn(name,number),original);
    await term.waitForElementState("hidden");
    assert.equal(await opens(),count);
    assert.equal(await fault(session,"clear"),1);
    console.log(name,"display recovered, same process");
  } finally {
    await fault(session,"clear");
    await session.detach();
  }
}
function changed(before,after) {
  assert.notEqual(after[0],before[0]);
  assert.notEqual(after[1],before[1]);
  assert.ok(before[2]);
  assert.equal(after[2],before[2]);
}
let faultAgent;
const failed = [];
async function swappedCredentials() {
  for (const [workspace, names, owner] of [["main", ["claude", "codex"], main],
                                           ["other", ["peerClaude", "peerCodex"], other]]) {
    await page.evaluate(w => window.activate(w), workspace);
    for (const name of names) {
      await focus(name);
      await see(name, /for shortcuts|bypass permissions on/);
      await send(name, "tangerine77");
    }
    const result = await until(() => owner.request("identity_control"),
      r => r.arrivals.length >= 2, "swapped keys " + workspace);
    assert.deepEqual(result.wrong.sort(), ["claude", "codex"], "swapped workspace keys were accepted");
    console.log(workspace, "swapped identities detected", result.wrong);
  }
}
async function checkIsolation(claude, codex, peerClaude, peerCodex) {
  for (const [name, original, first] of [["claude", claude, 73], ["codex", codex, 83]]) {
    if (name === "codex") await page.locator('.agent-toggle button[aria-label="Codex"]').click();
    await page.locator(".card.current .name[title=a]").waitFor();
    faultAgent = name;
    failed.length = 0;
    await clickProvider("b");
    await page.locator("button.recheck:enabled").waitFor();
    assert.deepEqual(failed, ["switch", "routing"]);
    await focus(name);
    await page.waitForTimeout(500);
    const count = (await report()).input_bytes[original[0]];
    const pastes = await page.evaluate(() => window.pastes);
    await page.keyboard.type("tangerine87");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Control+Shift+v");
    await page.waitForFunction(n => window.pastes > n, pastes);
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1000);
    const blocked = await report();
    assert.equal(blocked.input_bytes[original[0]], count);
    assert.deepEqual(blocked.arrivals, reports.get(main));
    assert.deepEqual(await native(name), original);
    await main.request("restore_credentials", {agent:name});
    await page.locator("button.recheck").click();
    await page.locator("button.recheck").waitFor({state:"hidden"});
    assert.deepEqual(await turn(name, first), original);
    await change("b", 0);
    assert.deepEqual(await turn(name, first+1, "b"), original);
    console.log(name, "paused: no PTY bytes or arrivals, rechecked and resumed");
  }
  await page.evaluate(() => window.activate("other"));
  assert.deepEqual(await turn("peerClaude",52),peerClaude);
  assert.deepEqual(await turn("peerCodex",62),peerCodex);
  console.log("isolation arrivals", JSON.stringify([...reports.values()]));
}
try {
  await Promise.all([main.request("runtime"), other.request("runtime")]);
  await page.exposeFunction("request", async (cmd,args) => {
    const owner = owners.get(args.sessionId) ?? (args.workspace === "/other" ? other : main);
    if (cmd === "open_session") owners.set(args.sessionId,owner);
    if (cmd === "cc_switch_switch" && faultAgent === args.agent) {
      await owner.request("invalidate_on_switch", {agent:faultAgent});
      faultAgent = undefined;
    }
    const result = await owner.request(cmd,args);
    if (result?.fixture_failure) {
      failed.push(result.fixture_failure);
      throw Error("fixture rejected " + result.fixture_failure);
    }
    return result;
  });
  await server.listen();
  await page.goto(server.resolvedUrls.local[0] + "src/features/terminal/__tests__/nativeContinuity.html");
  await page.waitForFunction(() => window.opens?.length===7 && document.querySelectorAll(".tab.running").length===4);
  Object.assign(ids,await page.evaluate(() => window.ids));
  await send("bash", "bash -c 'for ((i=1; ; i++)); do echo STEP=$i; sleep .1; done'");
  await see("bash", /STEP=\d+/);
  const bash = await native("bash",false);
  const step = async () => Number([...(await screen("bash").innerText()).matchAll(/STEP=(\d+)/g)].at(-1)?.[1]);
  const firstStep = await step();
  if (exchange) await swappedCredentials();
  else await continuity(bash, step, firstStep);
  assert.deepEqual(errors, []);
} catch (err) {
  console.error(err);
  console.log(await dialogs(), await writes(), await page.locator(".card .name,.banner").allInnerTexts());

  throw err;
} finally {
  await browser.close();
  await server.close();
  await Promise.all([main.stop(),other.stop()]);
}
console.log(exchange ? "exchange-keys PASS" : isolation ? "isolation PASS" : "native continuity PASS");


async function continuity(bash, step, firstStep) {
  const claude = await turn("claude",11);
  const codex = await turn("codex",21);
  const second = await turn("second",31);
  const retained = await turn("retained",41);
  await page.evaluate(() => window.activate("other"));
  const peerClaude = await turn("peerClaude",51);
  const peerCodex = await turn("peerCodex",61);
  await page.evaluate(() => window.activate("main"));
  if (isolation) return checkIsolation(claude, codex, peerClaude, peerCodex);
  {
    const previous = await page.locator(".cards").elementHandle();
    await page.locator('.agent-toggle button[aria-label="Codex"]').click();
    await previous.waitForElementState("hidden");
  }
  await page.locator('.card.current .name[title="a"]').waitFor();
  await interrupt("codex",29,codex);
  assert.deepEqual(await turn("codex",22),codex);
  await page.locator('.agent-toggle button').first().click();
  await page.locator('.name[title="Claude Official"]').waitFor();
  await interrupt("claude",19,claude);
  assert.deepEqual(await turn("claude",12),claude);
  await page.evaluate(([fail,exit]) => {
    window.failOnce = fail;
    window.exitOnce = exit;
  },[second[2],retained[2]]);
  const messages = await change("official",3);
  assert.equal((await pane("second")).sessionState,"failed");
  assert.match(messages[1], /fixture resume refused.*Current provider/);
  await focus("retained");
  await see("retained", /code 7/);
  await see("retained", /FIXTURE EXIT/);
  const restored = await turn("claude",13,"official");
  changed(claude,restored);
  assert.equal(await opens(),10);
  await tab("second").locator("button.reopen").click();
  const retried = await turn("second",32,"official");
  changed(second,retried);
  assert.deepEqual(await native("claude"),restored);
  assert.equal(await opens(),11);
  assert.deepEqual(await writes(),[["claude","claude-official"]]);
  await change("b",2);
  const direct = await turn("claude",14,"b");
  changed(restored,direct);
  changed(retried,await turn("second",33,"b"));
  const secondDirect = await native("second");
  await change("a",0);
  assert.deepEqual(await turn("claude",15),direct);
  assert.deepEqual(await native("second"),secondDirect);
  assert.deepEqual(await native("codex"),codex);
  {
    const previous = await page.locator(".cards").elementHandle();
    await page.locator('.agent-toggle button[aria-label="Codex"]').click();
    await previous.waitForElementState("hidden");
  }
  await page.locator(".card.current .name").filter({hasText:/^\s*a\s*$/}).waitFor();
  await change("official",1);
  const codexOfficial = await turn("codex",23,"official");
  changed(codex,codexOfficial);
  await change("b",1);
  const codexDirect = await turn("codex",24,"b");
  changed(codexOfficial,codexDirect);
  await change("a",0);
  assert.deepEqual(await turn("codex",25),codexDirect);
  await display("codex",26,codexDirect);
  assert.deepEqual(await native("claude"),direct);
  await display("claude",16,direct);
  assert.deepEqual(await native("bash",false),bash);
  await focus("bash");
  const lastStep = await until(step, value => value > firstStep + 100, "Bash progress");
  console.log("Bash",firstStep,"to",lastStep);
  await focus("retained");
  await see("retained", /code 7/);
  await see("retained", /FIXTURE EXIT/);
  assert.equal(await page.locator(".tab.exited.active").count(),1);
  assert.equal(await opens(),15);
  await page.evaluate(() => window.activate("other"));
  assert.deepEqual(await turn("peerClaude",52),peerClaude);
  assert.deepEqual(await turn("peerCodex",62),peerCodex);
  await page.evaluate(() => window.activate("main"));
  for (const [name,[sid]] of [["codex",codexDirect],["claude",direct]]) {
    await send(name,"/exit");
    const end = await until(report, r => sid in r.finished, name+" exit");
    assert.equal(end.finished[sid],0);
    assert.equal(end.sessions.find(s => s.session_id === sid).exit_code,0);
    await until(() => pane(name), p => !p, "remove " + name);
    console.log(name, "exit 0");
  }
  assert.deepEqual(await writes(),[["claude","claude-official"],["claude","b"],["claude","a"],
    ["codex","codex-official"],["codex","b"],["codex","a"]]);
  for (const [owner,expected] of reports) assert.deepEqual((await report(owner)).arrivals,expected);
  console.log("arrivals", ...reports.values());
}
