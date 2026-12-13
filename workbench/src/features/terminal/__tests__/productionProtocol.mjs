import assert from "node:assert/strict";
import { chromium } from "playwright";
import { preview } from "vite";

// Use the exact chunk preloaded by dist/index.html. Skip the Vue bootstrap,
// which needs native Tauri IPC, while retaining the production CSS and modules.
const server = await preview({ preview: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  browser = await chromium.launch();
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/index-*.js", route => route.fulfill({ contentType: "text/javascript", body: "" }));
  await page.goto(server.resolvedUrls.local[0]);
  const protocol = await page.locator('link[rel="modulepreload"][href*="/terminalProtocol-"]').getAttribute("href");
  assert.ok(protocol);
  const result = await page.evaluate(async url => {
    const { Terminal, installTerminalProtocolHandlers } = await import(url);
    const term = new Terminal({ allowProposedApi: true });
    installTerminalProtocolHandlers(term);
    term.open(document.querySelector("#app"));
    const replies = [];
    term.onData(data => replies.push(data));
    const completed = await new Promise(resolve => {
      const timer = setTimeout(() => resolve(false), 3000);
      term.write("A\x1b[8$p\x1b[?1007$pB", () => {
        clearTimeout(timer);
        resolve(true);
      });
    });
    // xterm paints after the write callback.
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return { replies, completed, screen: document.querySelector(".xterm-rows").innerText.trim() };
  }, protocol);
  console.log(protocol, { ...result, errors });
  assert.deepEqual(errors, []);
  assert.equal(result.completed, true);
  assert.deepEqual(result.replies, ["\x1b[8;0$y", "\x1b[?1007;0$y"]);
  assert.equal(result.screen, "AB");
} finally {
  await browser?.close();
  await server.close();
}
