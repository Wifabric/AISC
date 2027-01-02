// Installed Workbench only. Attach to the port chosen by our private WebView2 profile.
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
const { chromium } = createRequire(new URL("../../../workbench/package.json", import.meta.url))("playwright");
import { observe, autoSelection } from "./screen.mjs";
const [root, out, renderer, mode] = process.argv.slice(2);
let session, readyMs, faultHits;
const now = () => Math.floor(performance.now());
const errors = [], checks = [];
let page, browser;
async function until(fn, seconds = 30) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    const result = await fn();
    if (result) return result;
    await pause(250);
  }
  throw Error("timeout");
}
const role = (kind, name) => page.getByRole(kind, { name, exact: true });
const button = name => role("button", name).click();
async function check(name, fn) {
  const item = {case: name, status: "FAIL"};
  checks.push(item);
  const start = errors.length;
  try {
    await fn(item);
    if (errors.length !== start) throw Error("WebView error");
    item.status = "PASS";
  } catch (e) {
    item.reason = ["timeout", "renderer mismatch", "interaction over 30s", "WebView error",
      "focused xterm unavailable", "cannot read active screen"].includes(e.message) ? e.message : e.name;
  } finally {
    item.errors = errors.slice(start);
    await page.screenshot({path: join(out, name + ".png"), timeout: 5000});
  }
}
async function panel() {
  await button("供应商");
  for (const agent of ["Claude", "Codex"]) {
    await role("tab", agent).click();
    await role("radio", "直连").waitFor();
    await until(() => role("radio", "直连").isChecked(), 8);
    if (await page.getByRole("radiogroup").getByRole("radio").count() !== 2)
      throw Error("expected direct and routing only");
    await role("radio", "路由").waitFor();
    await page.getByTitle(agent === "Claude" ? "Claude Official" : "OpenAI Official", {exact:true}).first().waitFor();
  }
}
async function terminal(item, agent, shell) {
  const plain = agent === "bash";
  const verifyAuto = plain && mode === "--auto-recovery";
  const timeline = () => readFileSync(join(root,"data","logs","aisc.log"),"utf8");
  const before = verifyAuto ? timeline() : "";
  item.readyMs = readyMs;
  if (!shell || agent !== "codex") {
    await button("选择要新建的标签类型");
    if (plain) item.launchMs = now();
    await role("menuitem", shell ? "Bash" : agent === "codex" ? "Codex" : "Claude").click();
  }
  if (!shell) {
    const login = role("button", "官方账号登录（进入 TUI）");
    await login.waitFor({timeout:15000});
    item.launchMs = now();
    await login.click();
  }
  const input = page.locator(".xterm-helper-textarea:visible").last();
  await input.focus({timeout:15000});
  const read = await observe(session);
  const screen = async () => {
    const view = await read();
    item.renderer = view.renderer;
    if (verifyAuto && !item.auto) {
      await until(() => {
        const events = timeline();
        item.auto = events.startsWith(before) ? autoSelection(view.renderer,events.slice(before.length)) : null;
        return item.auto;
      }, 3);
    }
    if (view.renderer !== renderer) throw Error("renderer mismatch");
    return view;
  };
  if (shell) {
    await until(async () => (await screen()).text.trim().length > 2);
    if (!(await input.evaluate(el => el === document.activeElement))) throw Error("lost focus");
    if (plain) {
      // Echoed command text cannot satisfy the marker check.
      await page.keyboard.type("printf 'QA-%s\\n' READY");
      await page.keyboard.press("Enter");
      await until(async () => (await screen()).text.includes("QA-READY"));
      item.firstScreenMs = now();
      await page.keyboard.type("printf 'QA-%s\\n' INPUT");
      await page.keyboard.press("Enter");
      await until(async () => (await screen()).text.includes("QA-INPUT"), 5);
    } else {
      await page.keyboard.type(agent);
      item.launchMs = now();
      await page.keyboard.press("Enter");
    }
  }
  if (!plain) {
    const welcome = agent === "codex" ? /welcome to codex|sign in with chatgpt|openai codex|trust this directory/i
      : /welcome to claude|choose the text style|select login method|trust this folder|choose your theme/i;
    await until(async () => {
      const {text} = await screen();
      item.characters = text.trim().length;
      item.output = text.match(welcome)?.[0] ?? (item.characters ? "unrecognized" : "blank");
      return welcome.test(text) && item.characters > 40;
    });
    item.firstScreenMs = now();
    await pause(600);
    await page.screenshot({path:join(out, item.case + "-before.png")});
    const initial = await screen();
    await page.keyboard.press("ArrowDown");
    await until(async () => {
      const {text, styles} = await screen();
      return welcome.test(text) && (text !== initial.text || styles !== initial.styles);
    }, 5);
  }
  item.responseMs = now();
  item.inputResponse = true;
  if (item.responseMs - item.launchMs > 30000) throw Error("interaction over 30s");
}
try {
  const port = await until(() => {
    const dir = join(root,"webview");
    const file = readdirSync(dir,{recursive:true}).find(f => f.endsWith("DevToolsActivePort"));
    return file && Number(readFileSync(join(dir,file),"utf8").split("\n")[0]);
  });
  browser = await chromium.connectOverCDP("http://127.0.0.1:" + port, {timeout:10000});
  page = await until(() => browser.contexts().flatMap(c => c.pages()).find(p => /^https?:\/\/tauri\.localhost\//.test(p.url())));
  session = await page.context().newCDPSession(page);
  await session.send("Emulation.setDeviceMetricsOverride", {
    width: 1580, height: 960, deviceScaleFactor: 1, mobile: false
  });
  page.setDefaultTimeout(8000);
  page.on("pageerror", e => errors.push({type:e.name, frame:e.stack?.split("\n")[1]?.match(/at ([\w$.]+)/)?.[1]}));
  page.on("dialog", d => d.dismiss());
  await page.getByRole("textbox").first().fill(join(root,"workspace"));
  if (mode === "--official-refresh") {
    const { officialRefresh } = await import("./official-refresh.mjs");
    await officialRefresh(page, checks, ...process.argv.slice(6));
  } else {
    await button("下一步");
    await role("button","启动").click({timeout:60000});
    await role("button","供应商").waitFor({timeout:90000});
    readyMs = now();
    await check("providers",panel);
    for (const agent of ["codex","claude"]) {
      for (const shell of [true,false]) {
        await check((shell ? "bash-" : "tab-") + agent, item => terminal(item,agent,shell));
      }
    }
    await check("bash", item => terminal(item, "bash", true));
    if (["--recovery","--auto-recovery"].includes(mode) && checks.at(-1).status === "PASS") {
      const { exercise } = mode === "--auto-recovery"
        ? await import("./auto-recovery.mjs") : await import("./exercise.mjs");
      faultHits = await exercise(page, session, out, renderer, process.argv[6] === "--test-clipboard");
    }
  }
} catch(e) {
  checks.push({case:"desktop/setup",status:"FAIL",reason:e.name});
} finally {
  writeFileSync(join(out,"webview.json"),JSON.stringify({checks,errors,faultHits},null,2));
  await browser?.close();
}
