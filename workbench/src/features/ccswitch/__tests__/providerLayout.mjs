import assert from "node:assert/strict";
import { chromium } from "playwright";
import { createServer } from "vite";

// Exercise the production tab with the real CSS. Only the Tauri boundary is faked.
const server = await createServer({ server: { port: 0, host: "127.0.0.1", hmr: false } });
let browser;
try {
  await server.listen();
  browser = await chromium.launch();
  const page = await browser.newPage({ reducedMotion: "reduce" });
  page.setDefaultTimeout(5000);
  page.on("pageerror", console.error);
  const fixture = server.resolvedUrls.local[0] + "src/features/ccswitch/__tests__/providerLayout.html";
  const cases = new Set();
  for (const agent of ["Claude", "Codex"]) {
    for (const locale of ["zh-CN", "en-US"]) {
      for (const mode of ["routing", "direct"]) {
        await page.goto(fixture + "?locale=" + locale + "&mode=" + mode + "&agent=" + agent.toLowerCase());
        await page.locator(`[aria-label="${agent}"][aria-selected=true]`).waitFor();
        await page.locator('[data-mode="' + mode + '"][aria-checked=true]').waitFor();
        await page.locator(".card").nth(5).waitFor();
        assert.deepEqual(await page.locator("[data-mode]").evaluateAll(els => els.map(el => el.dataset.mode)), ["direct", "routing"]);
        assert.doesNotMatch(await page.locator(".ccswitch-tab").innerText(), /aggregate|聚合/i);
        // panelLayout.ts defaults to 320 and persists this width across window maximization.
        for (const [width, height, panel] of [[800, 600, 320], [800, 600, 240], [1920, 1080, 600]]) {
          cases.add([agent, locale, mode, panel].join("/"));
          await page.setViewportSize({ width, height });
          await page.locator("#app").evaluate(async (el, px) => {
            el.style.width = px + "px";
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          }, panel);
          assert.equal((await page.locator(".ccswitch-tab").boundingBox()).width, panel);
          const rows = await page.locator(".card").evaluateAll(cards => cards.map(card => {
            const name = card.querySelector(".name");
            const parts = [...card.querySelectorAll(".name,.url,.actual,.badge,.rank,.glyph,button")];
            const boxes = parts.map(el => el.getBoundingClientRect());
            const bounds = card.getBoundingClientRect();
            const overlaps = boxes.some((a, i) => boxes.slice(i + 1).some(b =>
              a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
            return {
              name: name.textContent.trim(), width: name.clientWidth, truncated: name.scrollWidth > name.clientWidth,
              fullName: name.title === name.textContent.trim() && getComputedStyle(name).textOverflow === "ellipsis",
              fits: boxes.every(b => b.left >= bounds.left && b.right <= bounds.right &&
                b.top >= bounds.top && b.bottom <= bounds.bottom),
              overlaps,
            };
          }));
          console.log(agent, locale, mode, width, panel, "name widths", rows.map(r => r.width));
          assert.equal(new Set(rows.slice(0, 5).map(r => r.name)).size, 5);
          assert.equal(new Set(rows.slice(0, 5).map(r => r.name[0])).size, 1);
          for (const [i, row] of rows.entries()) {
            assert(row.width >= 96 && row.fits && !row.overlaps, JSON.stringify(row));
            if (i < 3 || i === 5) assert(!row.truncated);
            else assert(row.truncated && row.fullName);
          }
          const tab = page.locator(".ccswitch-tab");
          assert(await tab.evaluate(el => el.scrollWidth <= el.clientWidth));
          const buttons = await tab.locator(".card button").all();
          assert.equal(buttons.length, 5 * (mode === "direct" ? 3 : 6) + 2);
          const official = tab.locator(".card").last();
          assert.equal(await official.locator(".name").innerText(), agent);
          assert.equal(await official.locator(".start").isDisabled(), mode !== "direct");
          assert.deepEqual(await tab.locator(".rank").allTextContents(), mode === "direct" ? [] : ["1", "2", "3"]);
          for (const button of buttons) {
            if (await button.isEnabled()) await button.click({ trial: true });
          }
          if (mode === "routing") {
            const alert = tab.getByRole("alert");
            for (const [zh, en, detail] of [
              ["关闭此工作区", "Close all session tabs", "migrate port"],
              ["已恢复旧配置", "previous configuration is in effect", "proxy enable failed (exit 91)"],
              ["恢复失败或无法核验", "could not be restored or verified", "failover queue order"],
            ]) {
              await page.waitForFunction(text => document.querySelector('[role="alert"]')?.innerText.includes(text),
                locale === "zh-CN" ? zh : en);
              const summary = alert.locator("summary");
              assert.equal(await summary.innerText(), locale === "zh-CN" ? "错误详情" : "Error details");
              assert.equal(await alert.locator("strong").innerText(), agent);
              if (await alert.locator("details[open]").count()) await summary.click();
              await summary.click();
              assert((await alert.innerText()).includes(detail));
              assert(await alert.evaluate(el => el.scrollWidth <= el.clientWidth &&
                [...el.querySelectorAll("button,summary,details")].every(child => {
                  const box = child.getBoundingClientRect(), bounds = el.getBoundingClientRect();
                  return box.left >= bounds.left && box.right <= bounds.right &&
                    box.top >= bounds.top && box.bottom <= bounds.bottom;
                })));
              await alert.getByRole("button", { name: locale === "zh-CN" ? "重试" : "Retry" }).click();
            }
            await alert.waitFor({ state: "detached" });
            await page.reload();
            await page.locator(".card").nth(5).waitFor();
          }
        }
      }
    }
  }
  assert.equal(cases.size, 24);
  for (const locale of ["zh-CN", "en-US"]) {
    await page.goto(fixture + "?legacy&agent=codex&mode=direct&locale=" + locale);
    await page.locator(".card:not(.current) button.start").first().click();
    const picker = page.locator(".context-picker");
    await picker.locator('input[value="excerpt"]').check();
    await picker.locator("textarea").fill("long-text-".repeat(30));
    for (const width of [240, 320, 600]) {
      await page.locator("#app").evaluate((el, px) => { el.style.width = px + "px"; }, width);
      await page.waitForFunction(px => document.querySelector(".ccswitch-tab").offsetWidth === px, width);
      assert(await page.locator(".ccswitch-tab").evaluate(el => el.scrollWidth <= el.clientWidth),
        `legacy Codex picker overflows at ${width}px in ${locale}`);
      await picker.locator("button.primary").click({ trial: true });
    }
  }
} finally {
  await browser?.close();
  await server.close();
}
