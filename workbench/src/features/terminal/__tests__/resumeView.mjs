import assert from "node:assert/strict";
import { chromium } from "playwright";
import { createServer } from "vite";

const server = await createServer({ server:{host:"127.0.0.1", port:0, strictPort:false, hmr:false} });
const browser = await chromium.launch();
try {
  await server.listen();
  const page = await browser.newPage({viewport:{width:1360,height:980}});
  const errors = [];
  page.on("pageerror",err=>errors.push(err.message));
  page.setDefaultTimeout(4000);
  const sessions = new Map();
  await page.exposeFunction("request", (cmd,args) => {
    if (cmd === "runtime") return args.workspace;
    if (cmd === "open_session") sessions.set(args.sessionId, {
      session_id:args.sessionId,agent:args.agent,owner:args.workspace,native_idle:true,
      conversation_id:args.resumeConversationId || "test-" + sessions.size,
    });
    if (cmd === "close_session") {
      sessions.delete(args.sessionId);
      return {reason:"user_close",exit_code:null};
    }
    if (cmd === "live_session_conversations")
      return {sessions:[...sessions.values()].filter(s => s.owner === args.workspace)};
    if (cmd === "cc_switch_providers") return {providers:[]};
    if (cmd === "cc_switch_routing") return {providers:[],mode:"direct"};
  });
  await page.goto(server.resolvedUrls.local[0] + "src/features/terminal/__tests__/nativeContinuity.html");

  await page.waitForFunction(() => document.querySelectorAll(".tab.running").length===4);
  const ids = await page.evaluate(() => window.ids);
  await page.locator('.tab[data-tab-id="' + ids.claude.tabId + '"] .tab-main').click();
  const split = page.locator('[data-tab="' + ids.claude.tabId + '"] .pane');
  const left = split.first().locator(".xterm-rows");
  const right = split.last().locator(".xterm-rows");
  const write = async (name, text) => page.evaluate(([name,text]) => {
    const sid = window.pane(name).sessionId;
    window.deliver({sid,event:{type:"output",bytes:btoa(text+"\r\n")}});
    return sid;
  },[name,text]);
  const old = await write("claude","OLD-A");
  await left.getByText("OLD-A").waitFor();
  await write("claude","OLD-B");
  await left.getByText("OLD-B").waitFor();
  const peer = await write("bash","PEER-A");
  await right.getByText("PEER-A").waitFor();
  const other = await right.elementHandle();
  assert.equal(await page.evaluate(() => window.reconnect()),true);
  assert.notEqual(await write("claude","NEW-A"),old);
  assert.equal(await write("bash","PEER-B"),peer);
  await right.getByText("PEER-B").waitFor();
  assert.ok(await other.evaluate(el => el.isConnected));

  await left.getByText("NEW-A").waitFor({timeout:1500});
  assert.doesNotMatch(await left.innerText(),/OLD-|Session exited/);
  assert.deepEqual(errors,[]);
  console.log("New PTY first output visible, split peer intact");
} finally {
  await browser.close();
  await server.close();
}
