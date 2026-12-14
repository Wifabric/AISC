import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {setTimeout as pause} from "node:timers/promises";

const file = name => fileURLToPath(new URL(name, import.meta.url));
const exec = (bin, ...args) => execFileSync(bin, args, {
  windowsHide: true, encoding: "utf8", timeout: 40000, stdio: ["ignore", "pipe", "pipe"]
}).trim();

export async function officialRefresh(page, checks, locale, label, pid) {
  const lang = (zh, en) => locale === "en-US" ? en : zh;
  const button = name => page.getByRole("button", {name, exact: true});
  await button(lang("下一步", "Next")).click();
  await button(lang("启动", "Start")).click({timeout: 60000});
  const panel = button(lang("供应商", "Providers"));
  await panel.waitFor({timeout: 90000});
  assert.match(label, /^label=io\.aisc\.workspace-key=.+$/);
  const id = exec("docker", "ps", "-q", "--filter", label);
  assert.match(id, /^[0-9a-f]{12}$/);
  exec("docker", "cp", file("official-marker.py"), id + ":/tmp/official-marker.py");
  const state = (agent, op="check") => JSON.parse(exec("docker", "exec", id,
    "python3", "/tmp/official-marker.py", agent, op));
  await panel.click();
  const current = page.locator(".card.current .start");
  await current.waitFor();
  const tabs = page.locator(".tab[data-tab-id]");
  if (await tabs.count()) {
    await tabs.first().hover();
    await tabs.first().locator(".icon.x").click();
    await tabs.first().waitFor({state:"detached"});
  }
  const confirm = async choice => {
    await current.click({noWaitAfter:true});
    exec("python", "-B", file("official-dialog.py"), pid, choice);
    await pause(800);
  };
  for (const agent of ["claude", "codex"]) {
    const other = agent === "claude" ? "codex" : "claude";
    await page.getByRole("tab", {name: agent === "claude" ? "Claude" : "Codex", exact:true}).click();
    await page.locator("[data-mode=direct]").waitFor();
    await pause(1000);
    for (const entry of ["initial","explicit"]) {
      const check = {case: agent+"-"+entry, status:"FAIL"};
      checks.push(check);
      if (entry === "explicit") state(agent, "explicit");
      const seeded = state(agent,"seed");
      check.selected = seeded.selected;
      assert.equal(seeded.selected, entry === "explicit" ? agent+"-official" : "default");
      state(other,"seed");
      await page.getByTitle(lang("刷新供应商列表","Refresh the provider list"),{exact:true}).click();
      await pause(1100);
      assert.deepEqual(state(agent), seeded);
      check.listPreserved = true;
      assert.equal(await current.innerText(), lang("刷新","Refresh"));
      await confirm("no");
      assert.deepEqual(state(agent), seeded);
      check.cancelPreserved = true;
      await confirm("yes");
      const until = Date.now()+20000;
      while (state(agent).present && Date.now()<until) await pause(300);
      check.cleared = !state(agent).present;
      check.otherPreserved = state(other).present;
      if (check.cleared && check.otherPreserved) check.status = "PASS";
    }
  }
}
