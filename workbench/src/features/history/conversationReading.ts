import type { ConversationReadMessage } from "../../types";

export interface ReadingTurn {
  id: number;
  questions: ConversationReadMessage[];
  skills: ConversationReadMessage[];
  activity: ConversationReadMessage[];
  answers: ConversationReadMessage[];
}

/** One evidence disclosure per user turn. Older transcripts lack phase:
 * assistant text before the last tool is progress, text after it is answer. */
export function readingTurns(messages: ConversationReadMessage[]): ReadingTurn[] {
  const turns: ReadingTurn[] = [];
  const owners = new Map<number, ReadingTurn>();
  function start(id: number): ReadingTurn {
    const turn: ReadingTurn = { id, questions: [], skills: [], activity: [], answers: [] };
    turns.push(turn);
    return turn;
  }
  let turn: ReadingTurn | undefined;
  let response: ConversationReadMessage[] = [];
  function finish() {
    if (!turn) return;
    const lastAction = response.reduce((last, m, i) => m.kind !== "message" && m.kind !== "compact" ? i : last, -1);
    response.forEach((m, i) => {
      // A compact summary is the reply to a /compact directive, never user input.
      // D-13: the argument/original prompt of a slash command is execution, not
      // a question — it arrives as kind "prompt" and falls into activity here.
      if (m.kind === "compact") turn!.answers.push(m);
      else if (m.kind === "prompt" || m.kind !== "message" || m.phase === "commentary" || (i < lastAction && m.phase !== "final_answer")) turn!.activity.push(m);
      else turn!.answers.push(m);
    });
    response = [];
  }
  for (const m of messages) {
    // Only a recorded ordinal establishes ownership. When an earlier page
    // arrives an independent skill can move under its newly loaded question.
    if (m.kind === "skill" && m.input) {
      const owner = owners.get(m.ordinal);
      if (owner) owner.skills.push(m);
      else {
        finish();
        turn = start(m.ordinal);
        turn.skills.push(m);
      }
      continue;
    }
    if ((m.role === "user" && m.kind === "message") || m.kind === "command") {
      if (!turn || response.length || m.input) {
        finish();
        turn = start(m.ordinal);
      }
      turn.questions.push(m);
      for (const skill of m.input?.skills ?? []) owners.set(skill.ordinal, turn);
    } else {
      if (!turn) turn = start(m.ordinal);
      response.push(m);
    }
  }
  finish();
  return turns;
}

/** Keep pasted Markdown/XML literal and interleave the existing attachment viewer. */
export function questionParts(m: ConversationReadMessage) {
  if (!m.input?.parts?.length) return [{ text: m.text, attachments: m.attachments }];
  return m.input.parts.map(part => {
    if ("text" in part) return { text: part.text, attachments: undefined };
    const attachment = m.attachments?.[part.attachment];
    return { text: "", attachments: attachment ? [attachment] : undefined };
  });
}

export type RecordLink = { kind: "web"; url: string } | { kind: "file"; path: string } | { kind: "anchor"; id: string };

/** Normalize presentation paths; the backend still owns symlink containment.
 *  Absolute workspace paths, URLs and bare filenames (D-21: the agent CLI
 *  often prints just the filename) all become clickable file links. */
export function recordLink(raw: string, workspace: string): RecordLink | null {
  if (/^https?:\/\//i.test(raw)) {
    try { const url = new URL(raw); return url.username || url.password ? null : { kind: "web", url: url.href }; } catch { return null; }
  }
  if (raw.startsWith("#")) return { kind: "anchor", id: raw.slice(1) };
  let path: string;
  // A literal '%' is a valid filename character; only decode when it parses.
  try { path = decodeURIComponent(raw); } catch { path = raw; }
  if (/^file:\/\//i.test(path)) {
    if (!/^file:\/\/\//i.test(path)) return null;
    path = path.replace(/^file:\/\/\//i, "/").replace(/^\/([a-z]:\/)/i, "$1");
  }
  path = path.replace(/\\/g, "/").replace(/(?::\d+(?::\d+)?|#L\d+(?:C\d+)?)$/, "");
  const root = workspace.replace(/\\/g, "/").replace(/\/$/, "");
  const compare = /^[a-z]:/i.test(root) ? path.toLowerCase() : path;
  const rootCompare = /^[a-z]:/i.test(root) ? root.toLowerCase() : root;
  if (root && compare.startsWith(rootCompare + "/")) path = path.slice(root.length + 1);
  else if (path.startsWith("/root/app/")) path = path.slice(10);
  else if (path.startsWith("/app/")) path = path.slice(5);
  path = path.replace(/^(?:\.\/)+/, "");
  if (!path || /[\x00-\x1f\x7f:?#]/.test(path) || path.startsWith("/") || path.split("/").some(p => p === ".." || p === "")) return null;
  return { kind: "file", path };
}
