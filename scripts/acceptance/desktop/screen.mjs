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
        const gl = [...screen.querySelectorAll(":scope > canvas")]
          .filter(c => c.getClientRects().length && c.width && c.height)
          .map(c => c.getContext("webgl2")).find(Boolean);
        const renderer = gl && !gl.isContextLost() ? "WebGL" :
          screen.querySelector(".xterm-rows") ? "DOM" : "unknown";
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
        return {renderer, top:buffer.viewportY, bottom:buffer.baseY, text:lines.join("\n"), styles:styles.join(",")};
      }.toString()
    });
    if (exceptionDetails) throw Error("cannot read active screen");
    return result.value;
  };
}

// Opt-in manual exercise only. Limit the failure to the same parent across remounts.
export async function fault(session, mode) {
  if (mode === "clear") {
    const {result} = await session.send("Runtime.evaluate", {
      expression:"window.__qaRestore?.()", returnByValue:true
    });
    return result.value;
  }
  const {exceptionDetails} = await session.send("Runtime.callFunctionOn", {
    objectId:await focusedTerm(session), arguments:[{value:mode}],
    functionDeclaration:function(mode) {
      if (window.__qaRestore) throw Error("already armed");
      const parent = this.element.parentElement;
      const proto = Object.getPrototypeOf(this);
      const original = proto.write;
      let hits = 0;
      window.__qaRestore = () => {
        proto.write = original;
        delete window.__qaRestore;
        return hits;
      };
      proto.write = function(...args) {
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
