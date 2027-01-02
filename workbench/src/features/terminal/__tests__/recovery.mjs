import assert from "node:assert/strict";
import { chromium } from "playwright";
import { createServer } from "vite";
import { recoveryMatrix } from "./recoveryMatrix.mjs";
import { recoveryTabs } from "./recoveryTabs.mjs";

const server = await createServer({ server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false } });
let browser;
try {
  await server.listen();
  browser = await chromium.launch({args:["--enable-unsafe-swiftshader"]});
  const url = server.resolvedUrls.local[0] + "src/features/terminal/__tests__/recovery.html";
  for (const renderer of ["DOM", "WebGL"]) {
    const target = await browser.newPage();
    target.setDefaultTimeout(5000);
    await recoveryMatrix(target, url, renderer, process.argv.includes("--pty"));
    await target.close();
    const tabs = await browser.newPage();
    tabs.setDefaultTimeout(5000);
    await recoveryTabs(tabs, new URL("recoveryTabs.html", url).href, renderer, process.argv.includes("--pty"));
    await tabs.close();
  }
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => { errors.push(error.message); console.error(error); });
  page.setDefaultTimeout(5000);
  const replies = ["\x1b[8;0$y", "\x1b[?1007;0$y"];
  for (const locale of ["en-US", "zh-CN"]) {
    await page.goto(url + "?fault=persistent&locale=" + locale);
    const alert = page.locator(".display-failure");
    await alert.waitFor();
    const buttons = await alert.locator("button").all();
    assert.equal(buttons.length, 3);
    for (const button of buttons) {
      await button.click({ trial: true });
      const box = await button.boundingBox();
      console.log(locale, await button.innerText(), box);
      assert(box.width >= 24 && box.height >= 24 && box.x >= 0 && box.x + box.width <= 160);
    }
    assert(await alert.evaluate(el => el.scrollWidth <= el.clientWidth));
    await buttons[1].click();
    await page.waitForFunction(() => window.actions.includes("copy"));
    await buttons[0].click();
    await buttons[2].click();
    await page.waitForFunction(() => window.actions.includes("close"));
    assert.deepEqual(await page.evaluate(() => window.actions), ["copy", "close"]);
    await page.goto(url + "?fault=persistent&locale=" + locale);
    await alert.waitFor();
    await page.evaluate(() => { window.fault = null; });
    await buttons[0].click();
    await page.waitForFunction(() => window.replies.length >= 2);
    assert.deepEqual(await page.evaluate(() => window.replies), replies);
    await alert.waitFor({ state: "detached" });
  }
  await page.goto(url + "?fault=partial&locale=en-US");
  await page.waitForFunction(() => window.replies.length >= 4, null, { timeout: 15000 });
  assert.deepEqual(await page.evaluate(() => window.replies), ["\x1b[0n", "\x1b[>0;276;0c", ...replies]);
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  await server.close();
}
