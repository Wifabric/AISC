// Read xterm's public buffer without selecting text (Workbench auto-copies selections).
// Only run inside our disposable WebView. Never serialize the heap or log screen text.
async function focusedTerm(session) {
  const objectGroup = "desktop-screen";
  await session.send("Runtime.releaseObjectGroup", {objectGroup});
  const {result} = await session.send("Runtime.evaluate", {expression:"Object.prototype", objectGroup});
  const {objects} = await session.send("Runtime.queryObjects", {prototypeObjectId:result.objectId, objectGroup});
  const {result:term} = await session.send("Runtime.callFunctionOn", {
    objectId:objects.objectId, objectGroup,
    functionDeclaration: function() {
      return this.find(obj => {
        try {
          const proto = Object.getPrototypeOf(obj);
          return typeof Object.getOwnPropertyDescriptor(proto, "loadAddon")?.value === "function"
            && obj.element?.contains(document.activeElement);
        } catch { return false; }
      });
    }.toString()
  });
  await session.send("Runtime.releaseObject", {objectId:objects.objectId});
  if (!term.objectId) throw Error("focused xterm unavailable");
  return term.objectId;
}

export async function observe(session) {
  const objectId = await focusedTerm(session);
  return async function read() {
    const {result, exceptionDetails} = await session.send("Runtime.callFunctionOn", {
      objectId, returnByValue:true,
      functionDeclaration:function() {
        const screen = this.element.querySelector(".xterm-screen");
        if (!screen?.getClientRects().length) throw Error("inactive view");
        const visible = el => el.clientWidth && el.clientHeight &&
          el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true});
        const dom = [...screen.querySelectorAll(".xterm-rows > div")].some(visible);
        // getContext alone can create a context on an unrelated bare canvas.
        const webgl = !dom && [...screen.querySelectorAll(":scope > canvas")].some(canvas => {
          if (!visible(canvas)) return false;
          const gl = canvas.getContext("webgl2");
          return gl && !gl.isContextLost() && gl.drawingBufferWidth && gl.drawingBufferHeight &&
            gl.getParameter(gl.CURRENT_PROGRAM);
        });
        const renderer = webgl ? "WebGL" : dom ? "DOM" : "unknown";
        const buffer = this.buffer.active;
        const lines = [], styles = [];
        for (let y = 0; y < this.rows; y++) {
          const line = buffer.getLine(buffer.viewportY + y);
          lines.push(line.translateToString(true));
          for (let x = 0; x < line.length; x++) {
            const c = line.getCell(x);
            if (c.getChars()) styles.push(c.getFgColor(), c.getBgColor(), c.isInverse(), c.isBold());
          }
        }
        // stream.py writes a complete line and CRLF. Read the live tail even while
        // the viewport is in scrollback. Never return the off-screen text.
        const last = buffer.baseY + buffer.cursorY;
        const tail = [last-2, last-1, last].filter(y => y >= 0)
          .map(y => buffer.getLine(y).translateToString(true)).filter(Boolean);
        const paused = tail.at(-1) === "QA-PAUSED";
        const counter = tail.at(paused ? -2 : -1)?.match(/^sid=\d+ pid=\d+ step=(\d+) session=[a-f0-9]{8} k=\d+ ansi=\d+ private=\d+$/);
        return {renderer, top:buffer.viewportY, bottom:buffer.baseY, text:lines.join("\n"),
          styles:styles.join(","), step:counter ? Number(counter[1]) : null, paused,
          rows:this.rows, cols:this.cols};
      }.toString()
    });
    if (exceptionDetails) throw Error("cannot read active screen");
    return result.value;
  };
}

// The fresh profile defaults to Auto. Correlate a single new Bash mount
// with its observed screen. Never copy log text (including the GPU name).
export function autoSelection(selected, events) {
  const signals = [];
  for (const line of events.split("\n")) {
    if (!line.trim()) continue;
    let e;
    try { e = JSON.parse(line); } catch { return null; }
    if (e?.source !== "ui" || e.event !== "ui_action") continue;
    const {action,outcome,error_code} = e;
    if (action === "renderer_mount") {
      if (outcome === "ok" && typeof error_code === "string" && error_code.startsWith("webgl|gpu=")) signals.push("webgl");
      else if (outcome === "error" && error_code === "webgl|construction_failed") signals.push("failed");
      else return null;
    } else if (action === "renderer_context_loss" && outcome === "error" &&
               error_code === "webgl|fallback_to_dom") signals.push("lost");
  }
  const sequence = signals.join();
  if (selected === "WebGL" && sequence === "webgl") return {selected,fallback:null};
  if (selected === "DOM" && sequence === "failed") return {selected,fallback:"construction_failed"};
  if (selected === "DOM" && sequence === "webgl,lost") return {selected,fallback:"context_loss"};
  return null;
}

// Disposable targets only. Limit the failure to the same parent across remounts.
export async function fault(session, mode) {
  if (mode === "clear") {
    const {result} = await session.send("Runtime.evaluate", {
      expression:"window.__qaRestore?.()", returnByValue:true
    });
    return result.value;
  }
  if (!["once", "repeat", "timeout", "refresh", "rebuild"].includes(mode)) throw Error("unknown display fault");
  const {exceptionDetails} = await session.send("Runtime.callFunctionOn", {
    objectId:await focusedTerm(session), arguments:[{value:mode}],
    functionDeclaration:function(mode) {
      if (window.__qaRestore) throw Error("already armed");
      const parent = this.element.parentElement;
      const proto = Object.getPrototypeOf(this);
      const original = proto.write;
      const refresh = proto.refresh;
      const open = proto.open;
      let hits = 0;
      window.__qaRestore = () => {
        proto.write = original;
        proto.refresh = refresh;
        proto.open = open;
        delete window.__qaRestore;
        return hits;
      };
      if (mode === "refresh") {
        proto.refresh = function(...args) {
          if (this.element?.parentElement === parent && !hits) {
            hits++;
            throw Error("test refresh fault");
          }
          return refresh.apply(this, args);
        };
        return;
      }
      if (mode === "rebuild") {
        // First fail the live write. Then block every new view for this host.
        proto.open = function(host) {
          if (host === parent) {
            hits++;
            throw Error("test open fault");
          }
          return open.call(this, host);
        };
      }
      proto.write = function(...args) {
        if (this.element?.parentElement === parent && mode === "timeout") {
          hits++;
          // xterm consumes the data, but the completion callback never arrives.
          return original.call(this, args[0]);
        }
        if (this.element?.parentElement === parent && (mode === "repeat" || !hits)) {
          hits++;
          throw Error("test fault");
        }
        return original.apply(this, args);
      };
    }.toString()
  });
  if (exceptionDetails) throw Error("unable to inject fault");
}
