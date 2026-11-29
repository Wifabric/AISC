/**
 * b25 fold parity (T6 C): the production adapter keeps only the stream
 * decoding/ANSI-stripping jobs now that the Markdown view renders through the
 * Work Records preview pipeline (RecordContent / recordMarkdown.ts).
 */
import { describe, expect, it } from "vitest";
import { decodeStreamChunks, stripTerminalAnsi } from "../markdownOutput";

describe("stripTerminalAnsi", () => {
  it("drops CSI colour and OSC 8 sequences while keeping readable text", () => {
    const raw =
      "\x1b[31mred\x1b[0m\n\x1b]8;;file:src/a.ts\x1b\\src/a.ts\x1b]8;;\x1b\\ end";
    expect(stripTerminalAnsi(raw)).toBe("red\nsrc/a.ts end");
  });

  it("normalizes carriage returns and removes stray control bytes", () => {
    expect(stripTerminalAnsi("a\r\nb\rc\x07")).toBe("a\nb\nc");
  });
});

describe("decodeStreamChunks", () => {
  it("decodes base64 chunks to UTF-8 text", () => {
    const b64 = (s: string) => Buffer.from(s, "utf-8").toString("base64");
    expect(decodeStreamChunks([b64("hello "), b64("world")])).toBe("hello world");
  });

  it("keeps the tail within the byte budget", () => {
    const b64 = (s: string) => Buffer.from(s, "utf-8").toString("base64");
    expect(decodeStreamChunks([b64("AAAA"), b64("BBBB")], 4)).toBe("BBBB");
  });
});
