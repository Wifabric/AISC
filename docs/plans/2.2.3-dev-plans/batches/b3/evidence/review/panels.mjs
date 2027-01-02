// Offline review of the real Vue components. Only the Tauri peer is synthetic.
// Run from the repository root with the Workbench dependencies installed.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { existsSync } from "node:fs";
const root = resolve("workbench");
const require = createRequire(resolve(root, "package.json"));
const { build } = await import(pathToFileURL(require.resolve("vite")));
const vue = (await import(pathToFileURL(require.resolve("@vitejs/plugin-vue")))).default;
const { chromium } = require("playwright");
const entry = resolve(root, "review-fixture.js").replaceAll("\\", "/");
const source = `
import { createApp, h } from 'vue';
import { createPinia } from 'pinia';
import { mockIPC, mockWindows } from '@tauri-apps/api/mocks';
import { i18n } from './src/i18n';
import { useSettingsStore } from './src/stores/settings';
import { useRuntimeStore } from './src/stores/runtime';
import Settings from './src/features/settings/SettingsTab.vue';
import Normal from './src/features/startup/LaunchSummary.vue';
import Wizard from './src/features/onboarding/OnboardingWizard.vue';
import Nodes from './src/features/usage/ProxyNodes.vue';
import './src/styles.css';
mockWindows("main");
const params = new URLSearchParams(location.search);
const panel = params.get("panel");
const names = ["01", "02"].map(suffix => "workspace-" + "synthetic".repeat(9) + suffix);
let phase = panel === "settings" ? "blocked" : "ready";
let confirmations = 0;
const calls = window.calls = [];
mockIPC((command, args) => {
  calls.push({command, args});
  if (command === "load_settings") return {
    revision: 1, ui: { font_scale:1.0,default_new_page:"workspace",default_tab_agent:"bash", language: "auto", theme: "system", explorer_ignore: [] },
    terminal: { font_family:"Consolas",font_size:14,line_height:1.2,letter_spacing:0,scrollback:5000,renderer:"auto",smooth_scroll_duration:100 }, window: {remember_geometry:true,close_behavior:"quit",geometry:null}, performance: {lowSpec:false,containerMemory:"3g",containerCpus:1.5}, hostTools: [], remoteMachines: [], issues: [],
  };
  if (command === "target_get") return { kind: "local", machine: null };
  if (command === "plugin:dialog|message") return ++confirmations === 1 ? "Cancel" : "Ok";
  if (command === "check_host_proxy_resources") return "v1.19.36";
  if (command === "enable_host_proxy") phase = "ready";
  if (command === "disable_host_proxy") phase = "disabled";
  if (["host_proxy_status", "enable_host_proxy", "disable_host_proxy"].includes(command)) {
    return {phase, version: "v1.19.36", impact: {revision:"fixture", workspaces:names},
      recovery: phase === "blocked" ? names.map(scope => ({scope, cause:"authentication", exhausted:true, attempt:5})) : []};
  }
  if (command.startsWith("onboarding_")) return {
    status: "in_progress", current_step: command === "onboarding_load" ? "network" : args.patch.currentStep ?? "complete",
    completed_steps: [], skipped_steps: [], schema_version:1, flow_version:1,
  };
  if (command === "runtime_preflight") return {
    spec: {network: "host_proxy"}, checks:[{id:"network",status:"pass"}],
    recommended_action:"reuse", matching_runtime_id:"existing", can_start:false,
  };
  if (command === "start_runtime") throw { code: "test-peer", message: "Isolated fixture stopped after launch request." };
  if (command === "load_history") return {revision: 1, workspaces: []};
  return null;
});
const app = createApp({render: () => h({settings: Settings, wizard: Wizard, normal: Normal, nodes: Nodes}[panel])});
app.use(createPinia()).use(i18n);
i18n.global.locale.value = params.get("lang");
await useSettingsStore().load();
const runtime = useRuntimeStore();
runtime.workspace = "C:/fixture";
runtime.runtimeId = "test";
runtime.launch.network = "direct";
runtime.runtimeSnapshot = {runtime_id:"test",state:"running",stale:false,config:{workspace:"C:/fixture",network:"direct"}};
if (panel === "normal") {
  runtime.launch.network = "host_proxy";
  runtime.runtimeId = "";
  runtime.runtimeSnapshot = null;
  await runtime.runPreflight();
}
if (panel === "nodes") {
  runtime.launch.network = "host_proxy";
  runtime.runtimeSnapshot.stale = true;
  runtime.runtimeSnapshot.config.network = "host_proxy";
}
app.mount("#app");
`;
const {output} = await build({
  root, configFile:false, logLevel:"error",
  plugins:[vue(), {name:"fixture", resolveId(id) { if (id === entry) return id; },
    load(id) { if (id === entry) return source; }}],
  build:{write:false,target:"esnext",minify:false,rollupOptions:{input:entry,output:{inlineDynamicImports:true}}},
});
const browser = await chromium.launch({
  ...(existsSync(chromium.executablePath()) ? {} : {channel:"msedge"}),
  args:["--disable-background-networking", "--no-first-run"],
});
const failed = [];
try {
  for (const lang of ["zh-CN","en-US"]) for (const panel of ["settings","wizard","normal","nodes"]) {
    const width = panel === "settings" ? 480 : 300;
    const page = await browser.newPage({viewport:{width,height:480},userAgent:"Windows NT 10.0"});
    page.setDefaultTimeout(3000);
    page.on("console", msg=>{ if(msg.type()==="error") console.log(msg.text()) });
    page.on("pageerror", e => failed.push([panel, lang, e.message]));
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.hostname !== "fixture.invalid") return route.abort();
      if (url.pathname === "/") return route.fulfill({contentType:"text/html",body:
        '<!doctype html><meta charset="utf-8"><style>#app{display:flex;flex-direction:column;overflow:auto}</style><div id="app"></div>' +
        output.map(asset => asset.type === "chunk" ? '<script type="module" src="/'+asset.fileName+'"></script>' :
          asset.fileName.endsWith(".css") ? '<link rel="stylesheet" href="/'+asset.fileName+'">' : '').join('')});
      const asset = output.find(x => "/"+x.fileName === url.pathname);
      if (!asset) return route.abort();
      return route.fulfill({body:asset.code ?? asset.source,contentType:asset.type==="chunk"?"application/javascript":"text/css"});
    });
    await page.goto("https://fixture.invalid/?panel="+panel+"&lang="+lang);
    const results = [];
    async function check(selector, index=0, click=true) {
      const item = page.locator(selector).nth(index);
      await item.scrollIntoViewIfNeeded();
      const geometry = await item.evaluate(element => {
        const b=element.getBoundingClientRect();
        const hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        const range=document.createRange();
        range.selectNodeContents(element);
        const clipped = [...range.getClientRects()].some(r => r.left < -1 || r.right > innerWidth+1);
        return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),
          visible: b.width>0 && b.height>0 && b.left>=-1 && b.right<=innerWidth+1 &&
            b.top>=-1 && b.bottom<=innerHeight+1 && !clipped && (!hit ? false : element.contains(hit))};
      });
      results.push([selector,index,geometry]);
      if (!geometry.visible) failed.push([panel,lang,selector,index,geometry]);
      if (click) await item.click();
    }
    try {
      if (panel === "settings") {
        await check(".nav-item",6);
        await check(".settings-pane > p[role=status]",0,false);
        await check(".settings-pane > p[role=status]",1,false);
        await check("[data-testid=enable-host-proxy]");
        await check("[data-testid=disable-host-proxy]");
        await check("[data-testid=disable-host-proxy]");
        await check(".note li",0,false);
        await check(".note li",1,false);
        await check("[data-testid=check-host-proxy]");
        const calls = await page.evaluate(()=>window.calls);
        assert.equal(calls.filter(c=>c.command==="disable_host_proxy").length,1);
        assert.equal(calls.filter(c=>c.command==="plugin:dialog|message").length,2);
        const message = calls.find(c=>c.command==="plugin:dialog|message").args.message;
        for (const suffix of ["01", "02"]) assert.ok(message.includes("workspace-" + "synthetic".repeat(9) + suffix));
        assert.ok(calls.some(c=>c.command==="check_host_proxy_resources"));
      } else if (panel === "wizard") {
        await check(".ob-net-options button",1);
        await check(".ob-actions .quiet");
        await check(".ob-probe",0,false);
        await check(".ob-btn.confirm");
        await check(".ob-actions .primary");
        await page.waitForFunction(()=>window.calls.some(c=>c.command==="runtime_preflight"));
        await check(".ob-actions .primary");
        await page.waitForFunction(()=>window.calls.some(c=>c.command==="onboarding_update" && c.args.patch.currentStep==="complete"));
        await check(".ob-actions .primary");
        await page.waitForFunction(()=>window.calls.some(c=>c.command==="start_runtime" && c.args.runtimeId==="existing" && c.args.network==="host_proxy"));
      } else if (panel === "normal") {
        await check(".summary .actions .primary");
        await page.waitForFunction(()=>window.calls.some(c=>c.command==="start_runtime" && c.args.runtimeId==="existing" && c.args.network==="host_proxy"));
      } else {
        await check(".view-host");
        await check("[role=status]",0,false);
        await check(".workspace-outage",0,false);
        await check(".view-workspace");
        assert.equal(await page.locator(".view-workspace").getAttribute("aria-pressed"),"true");
        assert.ok(!await page.evaluate(()=>window.calls.some(c=>c.command==="proxy_nodes")));
      }
    } catch (e) { failed.push([panel,lang,e.message, (await page.locator("body").innerText()).slice(0,350)]); }
    console.log(JSON.stringify({panel,lang,width,results}));
    await page.close();
  }
} finally { await browser.close(); }
assert.deepEqual(failed, []);
