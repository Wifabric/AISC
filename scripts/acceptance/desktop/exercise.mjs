import { createInterface } from "node:readline/promises";
import { join } from "node:path";
import { fault, observe } from "./screen.mjs";

// This is an operator-guided exercise. Never infer a signed result from the prompts.
export async function exercise(page, session, out) {
  const consoleInput = createInterface({input:process.stdin, output:process.stdout});
  const snap = async (name, prompt) => {
    await consoleInput.question(prompt + " Return here and press Enter to capture. ");
    await page.screenshot({path:join(out, name + ".png")});
  };
  const hits = {};
  try {
    await page.keyboard.type("python3 -B /root/app/stream.py");
    await page.keyboard.press("Enter");
    for (const mode of ["once", "repeat"]) {
      await snap(mode + "-before", "Check progress, both replies, scroll/zoom and type k once in the terminal.");
      await page.locator(".xterm-helper-textarea:visible").last().focus();
      const view = await (await observe(session))();
      if (!/sid=\d+ pid=\d+ step=/.test(view.text)) throw Error("missing stream task");
      await fault(session, mode);
      await snap(mode + "-after", mode === "once" ? "Verify recovery and fresh output." :
        "Wait 15s. Verify stopped retries, all actions and sanitized copy.");
      hits[mode] = await fault(session, "clear");
      console.log(mode, "write failures:", hits[mode]);
    }
    await snap("manual", "Click reload. Check progress and replies, type k once.");
    await snap("end", "Type q in the terminal and verify QA-END.");
    await snap("close-before", "Run python3 -B /root/app/stream.py again in Bash for the close test.");
    await page.locator(".xterm-helper-textarea:visible").last().focus();
    await fault(session, "repeat");
    await snap("close-after", "Check the error stays open until you choose Close tab. Check other tabs.");
    hits.close = await fault(session, "clear");
    return hits;
  } finally {
    await fault(session, "clear");
    consoleInput.close();
  }
}
