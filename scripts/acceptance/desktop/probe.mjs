// Installed Workbench only. Attach to the port chosen by our private WebView2 profile.
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
const { chromium } = createRequire(new URL("../../../workbench/package.json", import.meta.url))("playwright");
const [root, out] = process.argv.slice(2);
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
    item.reason = e.message.split("\n")[0].slice(0, 120);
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
  if (!shell || agent !== "codex") {
    await button("选择要新建的标签类型");
    await role("menuitem", shell ? "Bash" : agent === "codex" ? "Codex" : "Claude").click();
  }
  if (!shell) {
    const login = role("button", "官方账号登录（进入 TUI）");
    await login.click({timeout:15000});
  }
  if (await page.getByText("窗口太窄", {exact:true}).isVisible())
    throw Error("terminal viewport too narrow");
  const rows = page.locator(".xterm-rows:visible").last();
  const input = page.locator(".xterm-helper-textarea:visible").last();
  const screen = async () => (await rows.innerText()).replace(/\u00a0/g, " ");
  await rows.waitFor({timeout:15000});
  await input.focus();
  if (shell) {
    await until(async () => (await screen()).trim().length > 2);
    await page.keyboard.type(agent);
    await page.keyboard.press("Enter");
  }
  const welcome = agent === "codex" ? /welcome to codex|sign in with chatgpt|openai codex|trust this directory/i
    : /welcome to claude|choose the text style|select login method|trust this folder|choose your theme/i;
  const before = await until(async () => {
    const text = await screen();
    item.characters = text.trim().length;
    item.output = text.match(welcome)?.[0] ?? (item.characters ? "unrecognized" : "blank");
    return welcome.test(text) && item.characters > 40 && text;
  });
  item.firstScreen = true;
  // Navigation only. Never submit a login choice or a prompt.
  await pause(600);
  const snapshot = () => rows.evaluate(el => Array.from(el.children, line =>
    Array.from(line.children, s => [s.textContent,s.className.replace(/xterm-cursor[^ ]*/g,""),s.style.cssText])).flat().join("|"));
  const initial = await snapshot();
  await page.keyboard.press("ArrowDown");
  await until(async () => (await snapshot()) !== initial && welcome.test(await screen()), 5);
  item.inputResponse = true;
  item.characters = before.trim().length;
}
try {
  const port = await until(() => {
    const dir = join(root,"webview");
    const file = readdirSync(dir,{recursive:true}).find(f => f.endsWith("DevToolsActivePort"));
    return file && Number(readFileSync(join(dir,file),"utf8").split("\n")[0]);
  });
  browser = await chromium.connectOverCDP("http://127.0.0.1:" + port, {timeout:10000});
  page = await until(() => browser.contexts().flatMap(c => c.pages()).find(p => /^https?:\/\/tauri\.localhost\//.test(p.url())));
  const session = await page.context().newCDPSession(page);
  await session.send("Emulation.setDeviceMetricsOverride", {
    width: 1580, height: 960, deviceScaleFactor: 1, mobile: false
  });
  page.setDefaultTimeout(8000);
  page.on("pageerror", e => errors.push({type:e.name, frame:e.stack?.split("\n")[1]?.match(/at ([\w$.]+)/)?.[1]}));
  page.on("dialog", d => d.dismiss());
  await page.getByRole("textbox").first().fill(join(root,"workspace"));
  await button("下一步");
  await role("button","启动").click({timeout:60000});
  await role("button","供应商").waitFor({timeout:90000});
  await check("providers",panel);
  for (const agent of ["codex","claude"]) {
    for (const shell of [true,false]) {
      await check((shell ? "bash-" : "tab-") + agent, item => terminal(item,agent,shell));
    }
  }
} catch(e) {
  checks.push({case:"desktop/setup",status:"FAIL",reason:e.message.split("\n")[0].slice(0,120)});
} finally {
  writeFileSync(join(out,"webview.json"),JSON.stringify({checks,errors},null,2));
  await browser?.close();
}
