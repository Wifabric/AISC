import { Terminal } from "@xterm/xterm";
import { isEraseScrollbackRequest } from "./scrollOwnership";

export { Terminal };

// Codex is not an alt-screen TUI. It clears scrollback with ED3 on startup;
// suppressing that sequence preserves history and avoids the xterm viewport
// reset. ED0/ED2 still execute so terminal UIs can redraw normally.
export function installTerminalProtocolHandlers(target: Terminal): void {
  // Codex 0.172 asks about alternate scroll before drawing its first frame.
  // xterm 6 does not implement mode 1007. Answer DECRQM explicitly so the
  // WebView can continue parsing the rest of the same PTY write.
  target.parser.registerCsiHandler(
    { prefix: "?", intermediates: "$", final: "p" },
    (params) => {
      if (params.length !== 1 || params[0] !== 1007) return false;
      target.input("\x1b[?1007;0$y", false);
      return true;
    },
  );
  target.parser.registerCsiHandler(
    { final: "J" },
    (params) => isEraseScrollbackRequest(params),
  );
}
