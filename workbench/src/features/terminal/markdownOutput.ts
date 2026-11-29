/**
 * b25 fold parity (T6 C): after the opt-in Markdown view moved onto the
 * preview pipeline, this module only decodes the pane's buffered text stream
 * for that view.
 *
 * The live PTY path stays byte passthrough
 * (`workspaceRuntime.paneStreams -> Terminal.writeChunks -> term.write`) so
 * TUI/ANSI sessions are never re-parsed. When the user turns on a pane's
 * Markdown view we decode the SAME buffered text stream, drop the terminal
 * control sequences, and hand it to the preview renderer
 * (`RecordContent` / `recordMarkdown.ts`), which owns the display affordances
 * (code folding, path links).
 */
const CSI_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]/g;
const OSC_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;
/** Two-byte / charset escapes left over after CSI+OSC (e.g. ESC ( B). */
const ESC_TWO_RE = /\x1b[()#][0-9A-Za-z]|\x1b[@-_]/g;
/** C0 controls except \n and \t, plus DEL. */
const CONTROL_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g;

/** Strip terminal control sequences from a text stream, keeping the readable
 * characters. `\r\n` collapses to `\n`; lone `\r` (progress redraws) becomes a
 * newline so the text view does not overwrite lines. */
export function stripTerminalAnsi(text: string): string {
  return text
    .replace(OSC_RE, "")
    .replace(CSI_RE, "")
    .replace(ESC_TWO_RE, "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(CONTROL_RE, "");
}

function b64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8;
}

/** Decoded byte length of one base64 chunk, accounting for `=` padding. */
function b64DecodedLength(b64: string): number {
  let pad = 0;
  if (b64.endsWith("==")) pad = 2;
  else if (b64.endsWith("=")) pad = 1;
  return Math.floor((b64.length / 4) * 3) - pad;
}

/** Decode the tail of a pane's buffered base64 chunks as UTF-8 text, keeping
 * at most `maxBytes` so a long session does not rebuild the entire view on
 * every refresh. */
export function decodeStreamChunks(chunks: string[], maxBytes = 512 * 1024): string {
  let total = 0;
  let start = chunks.length;
  while (start > 0) {
    const n = b64DecodedLength(chunks[start - 1]);
    if (total + n > maxBytes && total > 0) break;
    total += n;
    start--;
  }
  const bytes = new Uint8Array(total);
  let off = 0;
  for (let i = start; i < chunks.length; i++) {
    const u8 = b64ToBytes(chunks[i]);
    bytes.set(u8, off);
    off += u8.length;
  }
  return new TextDecoder("utf-8", { fatal: false }).decode(bytes);
}
