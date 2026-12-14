<script setup lang="ts">
import SessionDirectory from "../workspace/SessionDirectory.vue";

/**

 * Terminal component (S2.2.a): tab-scoped PTY view.

 *

 * - Each non-idle tab renders one Terminal instance; only the active tab is

 *   visible (v-show in App.vue). Hidden tabs keep running (03 §六.8).

 * - Watches the tab's `sessionId`; on change opens a session via a Tauri

 *   Channel<PtyEvent> (channel created before the invoke, so no first-screen

 *   output is lost - S1.3 invariant).

 * - Output events: base64 bytes -> Uint8Array -> term.write.

 * - onData: UTF-8 encode -> write_session (paste capped backend-side).

 * - ResizeObserver throttled + re-fit when the tab becomes visible.

 * - PTY Exit is the single terminal signal (03 §五.2); reported to the store

 *   which merges duplicate terminate/exit results into one TabExit.

 *

 * G-03/G-11 (Step 11): SearchAddon (Ctrl+F search bar, prev/next, case,

 * Esc close), context menu (copy/paste/search/clear) via the Tauri clipboard

 * plugin (only read-text/write-text granted), and per-pane dispose of all

 * addons/listeners in onBeforeUnmount (03 §七).

 */

import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { getVersion } from "@tauri-apps/api/app";
import { useI18n } from "vue-i18n";

import type { ITerminalOptions } from "@xterm/xterm";
import { Terminal, installTerminalProtocolHandlers } from "./terminalProtocol";

import { FitAddon } from "@xterm/addon-fit";

import { WebglAddon } from "@xterm/addon-webgl";

import { SearchAddon } from "@xterm/addon-search";

import { readImage, readText, writeText } from "@tauri-apps/plugin-clipboard-manager";

import "@xterm/xterm/css/xterm.css";

import { useRuntimeStore } from "../../stores/runtime";

import { computeDisplayFrom } from "../../domain/streamBuffer";

import { useSettingsStore } from "../../stores/settings";

import { useToastStore } from "../../stores/toast";

import { AGENTS } from "../../stores/tabLayout";

import {

  resizeSession,

  sessionReadSpool,

  writeSession,

  workspaceUploadImage,

} from "../../lib/ipc";

import { sameTermSize, shouldSendSize, type TermSize } from "./resizeSync";

import { WORKSPACE_PATH_MIME } from "../../lib/workspaceDnd";

import { containerPathFor, quoteForTerminal } from "./dropPath";

import { resolveRenderer, terminalTheme, webglGpuSummary } from "./renderer";

import { alignSpoolPage, linearizeSpoolPage } from "./spoolReplay";
import {
  createAltScreenDetector,
  createScrollOwnership,
  isTerminalGeneratedInput,
} from "./scrollOwnership";

import { createCodexMouseSelectionBypass } from "./codexMouseSelection";

import { effectiveTheme } from "../../theme";

import { findLeaf } from "../../stores/paneTree";

import { prefersReducedMotion } from "../../lib/accessibility";

import type { LaunchAgent } from "../../types";

const { t } = useI18n();

const props = defineProps<{ tabId: string; paneId: string }>();

const store = useRuntimeStore();

const settingsStore = useSettingsStore();

const container = ref<HTMLDivElement | null>(null);

const searchInput = ref<HTMLInputElement | null>(null);

// G-17: the Terminal is pane-scoped (a split tab has one instance per leaf).

// It is a PURE VIEW: the store owns the session channel + output buffer

// (paneStreams), so remounting a pane (tree restructure) never re-opens or

// drops the session.

const tab = computed(() => store.tabs.find((t) => t.tabId === props.tabId));

const pane = computed(() => tab.value?.panes[props.paneId] ?? null);

const sessionId = computed(() => pane.value?.sessionId ?? null);

const visible = computed(

  () => store.activeTabId === props.tabId && tab.value?.activePaneId === props.paneId

);

/** Whether this pane has a live session (paste/copy enabled, G-11). */

const sessionLive = computed(() => {

  const st = pane.value?.sessionState;

  return st === "starting" || st === "running" || st === "closing";

});

/** G-17: the session type of this pane's leaf (bash / claude / codex /

 *  cc-switch) — drives TUI-specific behaviors. */

const leafSessionType = computed(

  () => (tab.value ? findLeaf(tab.value.tree, props.paneId)?.sessionType ?? null : null)

);

/** G-17: cc-switch panes are a config TUI - no split offered (user feedback). */

const isCcSwitch = computed(() => leafSessionType.value === "cc-switch");

let term: Terminal | null = null;

let detachCodexMouseSelection: (() => void) | null = null;

let fit: FitAddon | null = null;

let webgl: WebglAddon | null = null;

let searchAddon: SearchAddon | null = null;

let resizeTimer: number | null = null;

let resizeObserver: ResizeObserver | null = null;

// B-05: size-convergence state. `lastConfirmedSize` is the size the PTY

// actually accepted (not merely what fit proposed); `resizeSyncFailed`

// forces the heal tick to retry after a rejected resize_session.

let lastConfirmedSize: TermSize | null = null;

let resizeSyncFailed = false;

/** 2.1.9 T4 (#28): the settled cell metrics for THIS terminal instance —

 *  see fitGrid. Reset on term re-init (font/renderer rebuild). */

let stickyCell: { w: number; h: number } | null = null;

/** 2.1.9 T4 r3: cooldown — sticky accepts a NEW value at most once per

 *  second (the first measurement is immediate). A self-consistent

 *  measure→grid→measure loop otherwise overwrites sticky every tick and

 *  the two states chase each other forever. */

let stickyCellAt = 0;

let healTimer: number | null = null;

// B-05 手测 2 (narrow-TUI guard): full-screen TUIs (claude/codex/cc-switch)

// render structural garbage below a minimum width; instead of showing the

// wreckage, cover the pane with a "widen the window" hint. The session keeps

// running underneath — widening lifts the overlay and the final WINCH-driven

// redraw lands cleanly.

// 2.1.9 O9-反馈 (2026-09-02 #5c): the bash EXEMPTION was removed — an agent

// TUI launched INSIDE bash garbles just the same and previously had no guard

// at all; below 60 cols a pane is unusable for plain shell work too.

const NARROW_TUI_MIN_COLS = 60;

const termCols = ref(80);

const narrowTui = computed(

  () =>

    leafSessionType.value !== null &&

    visible.value &&

    termCols.value < NARROW_TUI_MIN_COLS,

);

// G-03 search overlay state.

const searchOpen = ref(false);

const searchTerm = ref("");

const caseSensitive = ref(false);

const searchResult = ref<{ current: number; total: number } | null>(null);

// G-11 context menu state.

const ctxMenu = ref<{ x: number; y: number } | null>(null);

/** G-17: after picking a split axis, choose which session type to open. */

const splitPicker = ref<{ x: number; y: number; axis: "horizontal" | "vertical" } | null>(null);
const directory = ref("");

const hasSelection = ref(false);

/** b12: Codex can clear xterm selection during a redraw before right-click opens. */
const lastSelectionText = ref("");

const canCopy = computed(() => hasSelection.value || lastSelectionText.value.length > 0);

/** G-06: build the Terminal from the typed settings (02 §三.4 table). Values

 * come from the backend; when settings are not yet loaded the xterm native

 * defaults are used (never a second hardcoded default copy). The renderer

 * enum is consumed by `mountWebgl`, never written into term.options. */

function terminalOptions(): ITerminalOptions {

  const s = settingsStore.doc?.terminal;

  return {

    fontFamily: s?.font_family || undefined,

    fontSize: s?.font_size,

    lineHeight: s?.line_height,

    letterSpacing: s?.letter_spacing,

    scrollback: s?.scrollback,
    overviewRuler: { width: 12 },
    // b9 手测 #3: 右键先选词——TUI（codex 等）接管鼠标后拖选不产生选区，
    // 用户「选中文本右键复制」时按钮恒灰。rightClickSelectsWord 让右键
    // 本身建立选区，随后的自定义菜单「复制」可用并写入系统剪贴板。
    rightClickSelectsWord: true,
    macOptionClickForcesSelection: true,

    // Stage 6 (UX-03): reduced motion zeroes the terminal smooth scroll too.

    smoothScrollDuration: prefersReducedMotion() ? 0 : s?.smooth_scroll_duration,

    convertEol: false,

    cursorBlink: true,

    theme: terminalTheme(effectiveTheme.value),

  };

}

/** G-06 (A-G06-1/2): load the WebglAddon per the Workbench renderer setting.

 * Construction failure and context loss both dispose the addon, falling back

 * to the DOM renderer - the session/PTY are untouched.

 * O3 (D-11): every outcome lands on the shared timeline via the store

 * choke point — renderer activation was previously invisible, so low-end

 * devices silently soft-rendered with nothing to correlate against. */

function mountWebgl() {

  const choice = resolveRenderer(settingsStore.doc?.terminal.renderer ?? "auto", true);

  if (choice !== "webgl") return;

  try {

    const addon = new WebglAddon();

    addon.onContextLoss(() => {

      // Disposal hands rendering back to the DOM renderer automatically.

      addon.dispose();

      if (webgl === addon) webgl = null;
      if (visible.value) refreshView();

      store.logRendererEvent("context_loss", "error", "webgl|fallback_to_dom");

    });

    term!.loadAddon(addon);

    webgl = addon;

    const gpu = webglGpuSummary();

    store.logRendererEvent(

      "mount",

      "ok",

      `webgl|gpu=${gpu?.renderer ?? "unknown"}|soft=${gpu?.software ?? "unknown"}`,

    );

  } catch {

    /* construction failure (A-G06-2): stay on the DOM renderer */

    store.logRendererEvent("mount", "error", "webgl|construction_failed");

  }

}

/** G-03/A-G03-1: load SearchAddon (per pane, disposed with the Terminal). */

function mountSearch() {

  try {

    const addon = new SearchAddon();

    addon.onDidChangeResults((r) => {

      searchResult.value = { current: r.resultIndex, total: r.resultCount };

    });

    term!.loadAddon(addon);

    searchAddon = addon;

  } catch {

    searchAddon = null;

  }

}

let scrollOwnership = createScrollOwnership();
let altScreenDetector = createAltScreenDetector();

function enterLivePromptForInput(): void {
  if (scrollOwnership.onUserInput()) term?.scrollToBottom();
}

let wheelFrame = 0;
let mouseFrame = 0;
let mouseSession = "";
let mouseReports = "";
const inputEncoder = new TextEncoder();

function flushMouseReports() {
  if (mouseFrame) cancelAnimationFrame(mouseFrame);
  mouseFrame = 0;
  if (mouseReports) {
    void writeSession(mouseSession, Array.from(inputEncoder.encode(mouseReports))).catch(() => {});
    mouseReports = "";
  }
}

function cancelWheelCheck() {
  if (wheelFrame) cancelAnimationFrame(wheelFrame);
  wheelFrame = 0;
}

function onTerminalWheelCapture(event: WheelEvent): void {
  // xterm 6 scrolls an internal SmoothScrollableElement; the legacy viewport
  // element does not expose native scroll metrics. Capture at the component
  // root because xterm consumes wheel events during the bubble phase.
  const buffer = term?.buffer.active;
  if (!buffer || buffer.type !== "normal") return;
  if (event.deltaY < 0) {
    cancelWheelCheck();
    scrollOwnership.onUserScrollAway();
    return;
  }
  if (event.deltaY > 0 && !wheelFrame) {
    wheelFrame = requestAnimationFrame(() => {
      wheelFrame = 0;
      const next = term?.buffer.active;
      if (next?.type === "normal" && next.viewportY >= next.baseY) {
        scrollOwnership.onUserScrollAtBottom();
      }
    });
  }
}

function attachTerminalWheelListener(): void {
  container.value?.addEventListener("wheel", onTerminalWheelCapture, { capture: true, passive: true });
}

function detachTerminalWheelListener(): void {
  cancelWheelCheck();
  flushMouseReports();
  container.value?.removeEventListener("wheel", onTerminalWheelCapture, { capture: true });
}

function onTermData(data: string) {
  // b3: input means the user is returning to the live prompt. Do it before
  // sending so the pasted/typed echo lands in the visible present. xterm's
  // automatic focus reports also arrive through onData and must not claim
  // keyboard ownership.
  if (data.length > 0 && !isTerminalGeneratedInput(data)) enterLivePromptForInput();
  const sid = sessionId.value;
  if (!sid) return;
  if (/^\x1b\[<\d+;\d+;\d+[Mm]$/.test(data)) {
    if (mouseSession !== sid || mouseReports.length >= 8192) flushMouseReports();
    mouseSession = sid;
    mouseReports += data;
    if (!mouseFrame) mouseFrame = requestAnimationFrame(flushMouseReports);
    return;
  }
  // Send pending mouse bytes and this keystroke together, in PTY order.
  if (mouseFrame && mouseSession === sid) {
    cancelAnimationFrame(mouseFrame);
    mouseFrame = 0;
    data = mouseReports + data;
    mouseReports = "";
  } else {
    flushMouseReports();
  }
  void writeSession(sid, Array.from(inputEncoder.encode(data))).catch(() => {});
}

function b64ToUint8(b64: string): Uint8Array {

  const bin = atob(b64);

  const u8 = new Uint8Array(bin.length);

  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);

  return u8;

}

/** Write a batch of base64 chunks in a SINGLE term.write (fewer xterm parses;

 * per-chunk writes make high-throughput output render slowly). */

function writeChunks(chunks: string[], trackAltScreen = true, done?: () => void): void {
  if (!term || chunks.length === 0) return;
  const currentTerm = term;
  const bytes = decodeChunks(chunks);
  // Historical pages are intentionally positioned by loadEarlier; only LIVE
  // alt-screen exit restores normal-buffer tracking for the current view.
  const altEvent = trackAltScreen ? altScreenDetector.feed(bytes) : null;
  currentTerm.write(bytes, () => {
    if (currentTerm !== term) return;
    done?.();
    if (currentTerm === term && altEvent?.exited && scrollOwnership.shouldFollowOutput()) {
      // xterm restores the saved viewport while parsing the exit sequence.
      // Let that restore settle before claiming ownership for live output.
      setTimeout(() => {
        if (currentTerm === term && scrollOwnership.shouldFollowOutput()) {
          currentTerm.scrollToBottom();
        }
      }, 0);
    }
  });
}

/** Decode base64 chunks to one buffer — the trimming path of loadEarlier
 * needs raw bytes to cut the window tail at a line boundary. */
function decodeChunks(chunks: string[]): Uint8Array {

  const totalB64 = chunks.reduce((n, c) => n + c.length, 0);

  const decoded = new Uint8Array(((totalB64 / 4) | 0) * 3);

  let off = 0;

  for (const b64 of chunks) {

    const u8 = b64ToUint8(b64);

    decoded.set(u8, off);

    off += u8.length;

  }

  return decoded.subarray(0, off);

}

/** v2.1.7 S6: first-screen quick-start card per session type (replaces the

 *  meaningless "terminal ready" line). Written ONLY when the pane has no

 *  buffered stream yet (fresh open); a rebuild of a live pane replays the

 *  real session instead — the card would otherwise duplicate mid-scrollback

 *  (it is view-only and never enters paneStreams). */

function writeWelcomeCard(): void {

  if ((store.paneStreams[props.paneId] ?? []).length > 0) return;

  const key =

    leafSessionType.value === "claude" || leafSessionType.value === "codex"

      ? `terminal.card.${leafSessionType.value}`

      : "terminal.card.bash";

  const card = t(key);

  for (const line of card.split("\n")) term?.writeln(line);

}

// At most one PTY batch awaits parsing. While the view is busy the rolling
// store retains new chunks, including queries that must receive LIVE replies.
type DisplayFailure = "write-timeout" | "write-error" | "refresh-error" | "rebuild-error";
const displayFailure = ref<DisplayFailure | null>(null);
let recovering = false;
let replaying = false;
// Keep the exact unacknowledged batch even if the rolling window advances.
// Only parser replies form a prefix. Keystrokes, mouse and focus never do.
let pendingBatch: { chunks: string[]; end: number; replies: number } | null = null;
let replyIndex = 0;
let writeTimer: number | null = null;

function cancelWriteDeadline() {
  if (writeTimer !== null) window.clearTimeout(writeTimer);
  writeTimer = null;
}

const copyStatus = ref<"pending" | "copied" | "failed" | null>(null);

async function copyDiagnostics() {
  const error = displayFailure.value;
  if (!error || copyStatus.value === "pending") return;
  const view = term;
  const renderer = webgl ? "webgl" : "dom";
  copyStatus.value = "pending";
  try {
    const version = await getVersion();
    await writeText(JSON.stringify({ error, version, renderer }));
    if (term === view) copyStatus.value = "copied";
  } catch {
    if (term === view) copyStatus.value = "failed";
  }
}

function reloadDisplay() {
  if (!displayFailure.value) return;
  copyStatus.value = null;
  displayFailure.value = null;
  recovering = true;
  rebuildTerminal();
  if (!displayFailure.value && visible.value) term?.focus();
}

function handleDisplayFault(reason: DisplayFailure) {
  cancelWriteDeadline();
  if (recovering) {
    displayFailure.value = reason;
    return;
  }
  recovering = true;
  rebuildTerminal();
}

function writeStreamBatch(chunks: string[], replay: boolean, onReady?: () => void) {
  replaying = replay;
  // A parser exception may occur asynchronously, leaving write without a
  // callback. Idle terminals, narrow grids and resize probes never arm this.
  const timer = window.setTimeout(() => handleDisplayFault("write-timeout"), 10_000);
  writeTimer = timer;
  try {
    writeChunks(chunks, true, () => {
      if (writeTimer !== timer) return;
      cancelWriteDeadline();
      replaying = false;
      // Require progress on live output before granting another attempt.
      if (!replay && pendingBatch) {
        consumed = pendingBatch.end;
        pendingBatch = null;
        recovering = false;
      }
      onReady?.();
      drainStream();
    });
  } catch {
    handleDisplayFault("write-error");
  }
}

function drainStream() {
  if (!term || displayFailure.value || writeTimer !== null) return;
  if (pendingBatch) {
    replyIndex = 0;
    writeStreamBatch(pendingBatch.chunks, false);
    return;
  }
  const chunks = store.paneStreams[props.paneId] ?? [];
  const total = store.streamCursor[props.paneId] ?? 0;
  const from = computeDisplayFrom(consumed, total, chunks.length);
  if (from >= chunks.length) return;
  pendingBatch = { chunks: chunks.slice(from), end: total, replies: 0 };
  replyIndex = 0;
  writeStreamBatch(pendingBatch.chunks, false);
}

/** G-06 (A-G06-3): rebuild the Terminal view in place for renderer/font-family

 * changes. The session is STORE-owned (output buffered in paneStreams), so the

 * rebuild disposes only the view and replays the buffer - the PTY/session are

 * untouched. */

function rebuildTerminal() {
  cancelWriteDeadline();
  try {
    replaceView();
  } catch {
    cancelWriteDeadline();
    displayFailure.value = "rebuild-error";
  }
}

function replaceView() {

  const host = container.value;

  if (!host || !term) return;

  detachCodexMouseSelection?.();
  detachCodexMouseSelection = null;
  const focused = document.activeElement === term.textarea;
  detachTerminalWheelListener();
  term.dispose(); // also disposes loaded addons (webgl/fit/search)

  webgl = null;

  searchAddon = null;

  searchResult.value = null;

  const target = createView(host);

  const chunks = store.paneStreams[props.paneId] ?? [];
  const total = store.streamCursor[props.paneId] ?? 0;
  const history = chunks.slice(0, computeDisplayFrom(consumed, total, chunks.length));
  const resume = () => {
    if (focused && visible.value) target.focus();
  };
  if (history.length) writeStreamBatch(history, true, resume);
  else {
    replaying = false;
    resume();
    drainStream();
  }

  if (visible.value) term.refresh(0, term.rows - 1);

  setTimeout(doResize, 0);

}

/** B-06: settle-once resize. Windows restore/maximize animates the window

 *  through a burst of intermediate sizes; acting on each step reflows the

 *  whole scrollback + forces a full TUI redraw per step (visible squeeze +

 *  flicker, 手测三轮). Reset the timer on every event and do ONE fit+send

 *  after 150ms of quiet — a discrete maximize lands ~150ms later, a drag

 *  snaps once on pause. The 2s heal tick backstops anything missed. */

function scheduleResize(reason: string) {

  if (resizeTimer !== null) window.clearTimeout(resizeTimer);

  resizeTimer = window.setTimeout(() => {

    resizeTimer = null;

    if (!visible.value) return;

    doResize(`settle:${reason}`);

  }, 150);

}

/** Named wrapper so removeEventListener stays paired after the reason

 *  parameter was added for the B-05 probe. */

function refreshVisibleTerminal() {
  if (!document.hidden && visible.value) refreshView();
}

function refreshView() {
  if (!term || displayFailure.value) return;
  try {
    term.refresh(0, term.rows - 1);
  } catch {
    handleDisplayFault("refresh-error");
  }
}

function onWindowResize() {

  scheduleResize("window");

}

/**

 * B-05: zoom-immune grid sizing. FitAddon mixes clientWidth (local layout

 * units) with character metrics across the app-zoom / counter-zoom boundary;

 * whenever effectiveScale < 1 (windows below 800×600 — the small-window

 * state) the mismatch feeds back on itself: fit → screen width → layout →

 * ResizeObserver → fit …, one column lost per round — the visible

 * 14px-per-150ms staircase squeeze (探针 02:18 轮实锤).

 *

 * Instead, BOTH numbers come from getBoundingClientRect on elements inside

 * the SAME zoomed subtree (a hidden probe span shares the terminal's font

 * settings), so every zoom factor cancels and the grid is exact. The addon

 * path stays as a fallback for jsdom / pre-layout zero-size boxes.

 */

function measureCell(): { w: number; h: number } | null {

  const host = container.value;

  if (!host) return null;

  const s = settingsStore.doc?.terminal;

  let probe = host.querySelector<HTMLElement>(".cell-probe");

  if (!probe) {

    probe = document.createElement("div");

    probe.className = "cell-probe";

    probe.setAttribute("aria-hidden", "true");

    host.appendChild(probe);

  }

  probe.textContent = "0000000000";

  const st = probe.style;

  st.position = "absolute";

  st.visibility = "hidden";

  st.whiteSpace = "pre";

  st.fontFamily = s?.font_family || "monospace";

  st.fontSize = `${s?.font_size ?? 14}px`;

  st.letterSpacing = `${s?.letter_spacing ?? 0}px`;

  st.lineHeight = String(s?.line_height ?? 1.2);

  const r = probe.getBoundingClientRect();

  if (r.width <= 0 || r.height <= 0) return null;

  return { w: r.width / 10, h: r.height };

}

/**

 * The REAL cell metrics as xterm itself renders them: `.xterm-screen` is

 * sized to cols × cellW and rows × rowH, device-pixel snapped by the

 * renderer. A CSS text probe can differ by a fraction of a pixel per cell

 * — across 140+ columns that clips text at the right edge (手测六轮红框),

 * and across 40+ rows it pushes the bottom rows (the input line) out of

 * the box (手测七轮 seq 1 100). Prefer this; the probe only bootstraps

 * the very first grid before any screen exists.

 */

function actualCell(): { w: number; h: number } | null {

  // b47: prefer xterm's OWN renderer cell (grid-independent, fractional) — the

  // `.xterm-screen`/cols measure below is self-referential and chases its own

  // device-pixel rounding (the CLI flicker). xterm 6 keeps the authoritative

  // cell on `_core._renderService.dimensions.css.cell`.

  const dims = (

    term as unknown as {

      _core?: { _renderService?: { dimensions?: { css?: { cell?: { width?: number; height?: number } } } } };

    }

  )?._core?._renderService?.dimensions;

  const cssCell = dims?.css?.cell;

  if (

    cssCell &&

    typeof cssCell.width === "number" &&

    typeof cssCell.height === "number" &&

    cssCell.width > 0 &&

    cssCell.height > 0

  ) {

    const cell = { w: cssCell.width, h: cssCell.height };

    if (cell.w >= 3 && cell.w <= 80 && cell.h >= 6 && cell.h <= 100) return cell;

  }

  const screen = container.value?.querySelector<HTMLElement>(".xterm-screen");

  if (!screen || !term || term.cols <= 0 || term.rows <= 0) return null;

  const r = screen.getBoundingClientRect();

  if (r.width <= 0 || r.height <= 0) return null;

  const cell = { w: r.width / term.cols, h: r.height / term.rows };

  // Garbage guard: mid-transition screens can report absurd metrics.

  if (cell.w < 3 || cell.w > 80 || cell.h < 6 || cell.h > 100) return null;

  return cell;

}

/** B-05 手测四轮: TUI floor — below the readable minimum BOTH grids (xterm

 *  + PTY) hold at the floor: the TUI never sees an absurd width (renderers

 *  wedge) and never renders into a mismatched xterm (garbled buffer).

 *  Widening then produces a DIFFERENT size, so the send fires, WINCH

 *  arrives and the TUI repaints cleanly. bash wraps fine and is exempt. */

function clampToFloor(cols: number): number {

  return leafSessionType.value !== null &&

    leafSessionType.value !== "bash" &&

    cols < NARROW_TUI_MIN_COLS

    ? NARROW_TUI_MIN_COLS

    : cols;

}

function applyGrid(cols: number, rows: number): void {

  if (!term) return;

  // Sanitize: show-transition frames have produced garbage measurements

  // (3468x435, 6x3 — probe 03:08/02:54 轮) — clamp to sane terminal bounds

  // before the grid, the overlay or the PTY ever sees them.

  cols = Math.min(Math.max(cols, 2), 512);

  rows = Math.min(Math.max(rows, 1), 256);

  termCols.value = cols; // narrow-overlay truth: the FITTED width

  const grid = clampToFloor(cols);

  if (grid !== term.cols || rows !== term.rows) {

    term.resize(grid, rows);


  }

}

function fitGrid(): void {

  if (!term) return;

  const host = container.value;

  const rect = host?.getBoundingClientRect();

  if (!rect || rect.width <= 0 || rect.height <= 0) {

    // jsdom / not laid out yet: fall back to the addon (tests drive it).

    fit?.fit();

    if (term) applyGrid(term.cols, term.rows);

    return;

  }

  // Cell metrics: xterm's own rendered screen first (self-calibrating),

  // the settings-font probe as the first-screen bootstrap. Both live in

  // the same zoom subtree, so every zoom factor cancels.

  const real = actualCell();

  // 2.1.9 T4 r2/r3: the probe BOOTSTRAPS ONLY, and sticky refreshes from

  // `real` under a 1s cooldown — an unconditional per-tick overwrite let

  // a self-consistent measure→grid→measure loop chase its own two states

  // (r2 miss; see telemetry above the next time it happens).

  const now = performance.now();

  // b45: `actualCell()` divides the renderer's device-pixel-ROUNDED screen

  // by the current grid, so the measured cell is a function of the grid

  // (screen = round(cols × cell)). Re-latching that round-trip once per

  // cooldown flips floor() between two neighbouring counts: the grid

  // resizes by one, a WINCH repaints the TUI and its full-width line

  // rewraps — content jumps up/down every heal tick (CLI 闪烁；拖侧边栏

  // 换一个宽度后消失). A <0.5px move is that screen rounding coming back

  // through cols/rows, not a new metric; only ≥0.5px (font/renderer/DPI)

  // may replace the sticky cell.

  if (

    real &&

    now - stickyCellAt > 1000 &&

    (!stickyCell ||

      Math.abs(real.w - stickyCell.w) >= 0.5 ||

      Math.abs(real.h - stickyCell.h) >= 0.5)

  ) {

    stickyCell = real;

    stickyCellAt = now;

  }


  const cellW = stickyCell?.w ?? 0;

  const cellH = stickyCell?.h ?? 0;

  if (cellW <= 0 || cellH <= 0) {

    // Pre-screen bootstrap only: the settings-font probe.

    const probe = measureCell();


    if (probe && probe.w > 0 && probe.h > 0) {

      const cols0 = Math.max(2, Math.floor(rect.width / probe.w));

      const rows0 = Math.max(1, Math.floor(rect.height / probe.h));

      applyGrid(cols0, rows0);

      return;

    }

    fit?.fit();

    if (term) applyGrid(term.cols, term.rows);

    return;

  }

  const cols = Math.max(2, Math.floor(rect.width / cellW));

  const rows = Math.max(1, Math.floor(rect.height / cellH));

  applyGrid(cols, rows);

  // One correction pass — gated on a WHOLE-CELL overflow (≥1px aggregate

  // against the box), never for sub-pixel snap noise: the old 0.01px gate

  // re-derived on every renderer rounding difference, which on

  // software-rendered VMs fed the same oscillation.

  const real2 = actualCell();

  if (real2) {

    const wSlack = rect.width - cols * real2.w;

    const hSlack = rect.height - rows * real2.h;

    if (wSlack < -1 || hSlack < -1) {

      const cols2 = Math.max(2, Math.floor(rect.width / real2.w));

      const rows2 = Math.max(1, Math.floor(rect.height / real2.h));

      if (cols2 !== cols || rows2 !== rows) {

        stickyCell = real2;

        stickyCellAt = now;

        applyGrid(cols2, rows2);

      }

    }

  }

}

/**

 * B-05 手测十轮(审查 terminal-render-review.md P0/P1): mask resize

 * repaints with a DECLARATIVE veil (template node → carries the scoped

 * data-v attribute; the previous imperative createElement node matched no

 * scoped rule and was invisible). Pin BEFORE any term.resize() so the

 * reflow frame never paints uncovered; release only after the backend

 * confirms the resize plus a PTY-redraw grace (bash 160ms / TUI 320ms),

 * guarded by a generation token so stale async releases cannot expose a

 * newer hold; 900ms failsafe; reduced motion skips the veil entirely.

 */

// 手测十二轮(对标 Explorer↔产物栏 200ms cross-fade 的柔和度): fade

// rides var(--duration-slow) (300ms) with the shared ease — keep

// VEIL_FADE_MS in sync with that token; graces lengthened accordingly.

const VEIL_FADE_MS = 300;

const VEIL_GRACE_BASH_MS = 320;

const VEIL_GRACE_TUI_MS = 480;

const VEIL_FAILSAFE_MS = 1200;

const veilOn = ref(false);

const veilFading = ref(false);

let veilGen = 0; // generation token: stale async releases no-op

let veilPainted = false; // has the veil actually painted (≥1 frame on)

let veilFailsafe: number | null = null;

let veilGraceMs = VEIL_GRACE_BASH_MS;

function veilGrace(): number {

  return leafSessionType.value !== null && leafSessionType.value !== "bash"

    ? VEIL_GRACE_TUI_MS

    : VEIL_GRACE_BASH_MS;

}

/** Pin the veil (opaque, instant). Safe to call repeatedly. */

function veilHold(graceMs?: number): void {

  if (prefersReducedMotion()) return;

  if (graceMs !== undefined) veilGraceMs = graceMs;

  veilGen += 1;

  veilFading.value = false;

  veilOn.value = true;

  veilPainted = false;

  const gen = veilGen;

  // Painted after two frames — releases before that are instant (the veil

  // never met the eye, so fading it out would itself be a flash).

  requestAnimationFrame(() =>

    requestAnimationFrame(() => {

      if (gen === veilGen) veilPainted = true;

    }),

  );

  if (veilFailsafe !== null) window.clearTimeout(veilFailsafe);

  veilFailsafe = window.setTimeout(() => veilRelease(gen), VEIL_FAILSAFE_MS);

}

/** Release the veil: fade out if it has painted, flip off instantly if it

 *  never did. `fromGen` discards releases belonging to an older hold. */

function veilRelease(fromGen?: number): void {

  const gen = fromGen ?? veilGen;

  if (gen !== veilGen) return; // stale — a newer hold owns the veil

  if (veilFailsafe !== null) {

    window.clearTimeout(veilFailsafe);

    veilFailsafe = null;

  }

  if (!veilOn.value) return;

  if (!veilPainted) {

    veilOn.value = false; // never painted → instant off, no fade flash

    return;

  }

  veilFading.value = true; // CSS transition to 0 (see .resize-veil.fading)

  window.setTimeout(() => {

    if (gen !== veilGen) return; // re-held mid-fade (hold() reset state)

    veilOn.value = false;

    veilFading.value = false;

  }, VEIL_FADE_MS + 60);

}

/**

 * B-05 手测九轮: serialize PTY resizes. Two resize_session invokes in

 * flight (e.g. the show-triggered sync racing a settle) can apply out of

 * order — the resize FILE then ends at the OLDER size while the frontend

 * records the newer one as confirmed, the mismatch is permanent (the heal

 * tick sees "converged" and never resends). One in flight; newer sizes

 * queue; only the LATEST queued size is sent when the current lands.

 */

let resizeInFlight = false;

let resizeQueued: TermSize | null = null;

function sendResize(sid: string, size: TermSize): void {

  if (resizeInFlight) {

    resizeQueued = size;

    return;

  }

  resizeInFlight = true;

  // Review P1 (方案 C): capture the veil generation AT SEND TIME. The ok

  // of an OLDER resize must never release a veil pinned by a newer hold —

  // capturing at ok-time would pick up the newer hold's token and fire.

  const veilGenAtSend = veilGen;

  resizeSession(sid, size.cols, size.rows)

    .then(() => {

      lastConfirmedSize = size;

      resizeSyncFailed = false;

      // Veil release: the PTY has the size; give its redraw the grace,

      // then fade.

      window.setTimeout(() => veilRelease(veilGenAtSend), veilGraceMs);

    })

    .catch((err: unknown) => {

      // B-05 (fix F2): a swallowed failure used to leave the PTY stuck at

      // the 80×24 spawn default forever. Record it on the shared timeline

      // (store choke point per the P4.5 layer contract) and let the heal

      // tick retry.

      resizeSyncFailed = true;

      const code =

        err && typeof err === "object" && "code" in err

          ? String((err as { code?: unknown }).code)

          : undefined;

      store.logTerminalResizeError(code);

    })

    .finally(() => {

      resizeInFlight = false;

      const next = resizeQueued;

      resizeQueued = null;

      if (next && sessionId.value && pane.value?.sessionState === "running") {

        sendResize(sessionId.value, next);

      }

    });

}

function doResize(reason = "tick") {

  if (!visible.value || !term || !fit || !sessionLive.value) return;

  try {

    const before = `${term.cols}x${term.rows}`;

    // Review P1: pin the veil BEFORE fitGrid — term.resize() reflows

    // synchronously inside it, and the intermediate frame must never paint

    // uncovered. Exceptions: the 2s heal tick (an unchanged fit must not

    // flash) and SHOW — the visible-watcher already pinned PRE-PAINT

    // (earlier than this call), and re-pinning here would bump the

    // generation and strand the watcher's fallback release.

    if (reason !== "tick" && reason !== "show") veilHold(veilGrace());

    fitGrid();

    if (before === `${term.cols}x${term.rows}` && reason !== "tick" && reason !== "show") {

      // Grid already correct — nothing to mask; release instantly (the

      // same-tick pin never painted, so there is no fade flash). SHOW is

      // exempt: every tab switch keeps the veil (手测十一轮) and lets the

      // watcher's fallback timer fade it out after the grace.

      veilRelease();

    }

    const sid = sessionId.value;

    // B-05 (fix F1): only send when the backend session is Running — a

    // Starting/Closing entry makes resize_session fail, which would just

    // noise the sync state. Fitting the xterm side above is still correct.

    if (!sid || pane.value?.sessionState !== "running") return;

    const size: TermSize = { cols: term.cols, rows: term.rows };

    // F5 + queue-aware skip: nothing to do when the PTY already confirmed

    // this grid, a queued send already carries it, and the last send

    // succeeded.

    if (

      !shouldSendSize(lastConfirmedSize, size, resizeSyncFailed) ||

      sameTermSize(resizeQueued, size)

    ) {

      return;

    }

    sendResize(sid, size);

  } catch {

    /* container not laid out yet */

  }

}

// --- G-03/A-G03-1 search ---

function openSearch() {

  searchOpen.value = true;

  void nextTick(() => searchInput.value?.focus());

}

function closeSearch() {

  searchOpen.value = false;

  searchTerm.value = "";

  searchResult.value = null;

  searchAddon?.clearDecorations();

  term?.focus();

}

function doSearch() {

  if (!searchAddon) return;

  if (!searchTerm.value) {

    searchResult.value = null;

    searchAddon.clearDecorations();

    return;

  }

  searchAddon.findNext(searchTerm.value, { caseSensitive: caseSensitive.value });

}

function searchNext() {

  if (searchAddon && searchTerm.value) {

    searchAddon.findNext(searchTerm.value, { caseSensitive: caseSensitive.value });

  }

}

function searchPrev() {

  if (searchAddon && searchTerm.value) {

    searchAddon.findPrevious(searchTerm.value, { caseSensitive: caseSensitive.value });

  }

}

/** Agent TUIs can enable mouse tracking at any time during a session. */
function attachCodexMouseSelection(): void {
  const host = container.value;
  if (!host) return;
  detachCodexMouseSelection?.();
  detachCodexMouseSelection = createCodexMouseSelectionBypass({
    host,
    getTerminalElement: () => term?.element ?? null,
    isAgentPane: () => leafSessionType.value === "codex" || leafSessionType.value === "claude",
    clearSelection: () => term?.clearSelection(),
  });
}

// --- G-11/A-G11-1 context menu ---

function onSelectionChange() {
  const sel = term?.getSelection() ?? "";
  hasSelection.value = sel.length > 0;
  lastSelectionText.value = sel;
  // b11: auto-copy selection to system clipboard (all terminals)
  if (sel) void writeText(sel).catch(() => null);
}

function onContextMenu(e: MouseEvent) {

  e.preventDefault();

  // Clamp to the viewport so the menu never overflows the window.

  const x = Math.min(e.clientX, window.innerWidth - 180);

  const y = Math.min(e.clientY, window.innerHeight - 150);

  ctxMenu.value = { x, y };

}

/** Stage 6 (UX-03): open the context menu from the keyboard (Menu key or

 *  Shift+F10) at the terminal centre, then move focus to the first item so

 *  arrows/Tab navigate immediately. Other keys pass through to xterm. */

function onTerminalKeydown(e: KeyboardEvent) {

  if (e.key !== "ContextMenu" && !(e.shiftKey && e.key === "F10")) return;

  e.preventDefault();

  const el = container.value;

  if (!el) return;

  const r = el.getBoundingClientRect();

  const x = Math.min(r.left + r.width / 2, window.innerWidth - 180);

  const y = Math.min(r.top + r.height / 2, window.innerHeight - 150);

  ctxMenu.value = { x, y };

  window.setTimeout(() => {

    el.querySelector<HTMLElement>(".ctx-menu button:not([disabled])")?.focus();

  }, 0);

}

function closeMenu() {

  ctxMenu.value = null;

  term?.focus(); // A-G11-1: menu close returns focus to the terminal

}

// --- G-17: split via the pane context menu + session-type picker ---

function openSplitPicker(axis: "horizontal" | "vertical", x: number, y: number) {

  splitPicker.value = { x, y, axis };

  ctxMenu.value = null;

}

function chooseSplitAgent(agent: LaunchAgent) {

  const p = splitPicker.value;

  splitPicker.value = null;

  term?.focus();

  if (!p) return;

  if (directory.value) store.splitTabPane(props.tabId, p.axis, agent, true, props.paneId, directory.value);
  else store.splitTabPane(props.tabId, p.axis, agent, true, props.paneId);

}

/** A-G03-2/A-G11-3: copy the current selection (keyboard + menu share this). */

async function doCopy() {

  const sel = term?.getSelection() || lastSelectionText.value;

  if (!sel) return;

  try {

    await writeText(sel);

  } catch (err) {

    term?.write(`\r\n\x1b[31m${t("terminal.clipboardError", { message: String(err) })}\x1b[0m\r\n`);

  }

}

/** Stage 11 (11d): drop target for a file dragged from the Explorer.

 *

 * Only the controlled workspace-path MIME is accepted (external/OS file

 * drags are ignored — the handler does not preventDefault for them, so the

 * browser keeps its default behaviour). The drop writes the shell-quoted

 * CONTAINER path (`/root/app/...`, D11-15) into the session via the existing

 * writeSession path — no Enter is appended, nothing executes (D11-09), and

 * the terminal regains focus so typing continues after the token. */

const dropActive = ref(false);

/** v2.1.13 (image-drag): OS images are accepted alongside the controlled

 *  workspace-path MIME. Windows WebView2 may report an empty File.type —

 *  the extension is the fallback signal. */

const IMAGE_EXT = /\.(png|jpe?g|gif|webp)$/i;

const UPLOAD_MAX_BYTES = 20 * 1024 * 1024;

const UPLOAD_MAX_FILES = 10;

function isImageFile(f: File): boolean {

  return (f.type && f.type.startsWith("image/")) || IMAGE_EXT.test(f.name);

}

function bytesToBase64(buf: Uint8Array): string {

  let binary = "";

  const chunk = 0x8000;

  for (let i = 0; i < buf.length; i += chunk) {

    binary += String.fromCharCode(...buf.subarray(i, i + chunk));

  }

  return btoa(binary);

}

function terminalNote(message: string, kind: "info" | "error" = "info"): void {

  // D-b6 hand-test: notes written into a full-screen agent TUI garble the

  // display - all image feedback goes through the global toast.

  useToastStore().push(message, { kind });

}

/** Upload OS image files to `<workspace>/.aisc/uploads/` and insert the

 *  quoted container path tokens into the PTY (no Enter, D11-09). */

async function uploadAndInsertImages(files: File[]): Promise<void> {

  const sid = sessionId.value;

  const ws = store.workspace;

  if (!sid || !sessionLive.value || !ws) {

    terminalNote(t("terminal.dropRejected"));

    return;

  }

  const tokens: string[] = [];

  let failed = 0;

  for (const f of files.slice(0, UPLOAD_MAX_FILES)) {

    try {

      if (f.size > UPLOAD_MAX_BYTES) throw new Error("file exceeds 20 MiB");

      const buf = new Uint8Array(await f.arrayBuffer());

      const rel = await workspaceUploadImage(ws, f.name, bytesToBase64(buf));

      tokens.push(quoteForTerminal(containerPathFor(rel.relative_path)));

    } catch (err) {

      failed += 1;

      terminalNote(

        t("terminal.dropImageFailed", { message: String(err) }),

        "error",

      );

    }

  }

  if (tokens.length === 0) return;

  try {

    enterLivePromptForInput();

    await writeSession(

      sid,

      Array.from(new TextEncoder().encode(tokens.join(" "))),

    );

    terminalNote(t("terminal.dropImageSaved", { count: tokens.length }));

    term?.focus();

  } catch {

    terminalNote(t("terminal.dropRejected"), "error");

  }

}

function onDragOver(e: DragEvent) {

  if (!e.dataTransfer) return;

  // Array.from: `types` is a DOMStringList on some engines, an array on others.

  const types = Array.from(e.dataTransfer.types);

  if (!types.includes(WORKSPACE_PATH_MIME) && !types.includes("Files")) return;

  e.preventDefault();

  e.dataTransfer.dropEffect = "copy";

  dropActive.value = true;

}

function onDragLeave() {

  dropActive.value = false;

}

async function onDrop(e: DragEvent) {

  e.preventDefault();

  dropActive.value = false;

  const relativePayload = e.dataTransfer?.getData(WORKSPACE_PATH_MIME) ?? "";
  const relativePaths = relativePayload
    .split("\n")
    .map((value) => value.trim())
    .filter(Boolean);
  const relativePath = relativePaths[0] ?? "";
  const sid = sessionId.value;

  if (relativePaths.length === 0 || !sid || !sessionLive.value) {

    // OS image drag: the controlled MIME is absent by definition — fall

    // through to the image upload path when Files are present.

    const files = Array.from(e.dataTransfer?.files ?? []).filter(isImageFile);

    if (files.length > 0 && relativePath === "") {

      await uploadAndInsertImages(files);

      return;

    }

    // Refuse quietly: local view message only, the PTY is untouched (02 §4).

    term?.write(`\r\n\x1b[90m${t("terminal.dropRejected")}\x1b[0m\r\n`);

    return;

  }

  const token = relativePaths
    .map((path) => quoteForTerminal(containerPathFor(path)))
    .join(" ");

  try {

    enterLivePromptForInput();

    await writeSession(sid, Array.from(new TextEncoder().encode(token)));

    term?.focus();

  } catch {

    term?.write(`\r\n\x1b[90m${t("terminal.dropRejected")}\x1b[0m\r\n`);

  }

}

/** A-G03-2/A-G11-4: paste clipboard content into the session. v2.1.13: an

 *  IMAGE on the host clipboard uploads to .aisc/uploads and inserts its

 *  container path (container agents cannot read the host clipboard

 *  themselves); plain text falls back to the historical readText paste. */

async function doPaste() {

  try {

    const img = await readImage();

    const rgba = await img.rgba();

    if (rgba.length > 0) {

      const sid = sessionId.value;

      const ws = store.workspace;

      if (!sid || !sessionLive.value || !ws) {

        terminalNote(t("terminal.dropRejected"));

        return;

      }

      try {

        const rel = await workspaceUploadImage(

          ws,

          `clipboard-${Date.now()}.png`,

          bytesToBase64(rgba),

        );

        const token = quoteForTerminal(containerPathFor(rel.relative_path));

        enterLivePromptForInput();

        await writeSession(sid, Array.from(new TextEncoder().encode(token)));

        terminalNote(t("terminal.pasteImageSaved"));

        return;

      } catch (err) {

        terminalNote(

          t("terminal.dropImageFailed", { message: String(err) }),

          "error",

        );

        return;

      }

    }

  } catch {

    /* no image on the clipboard — fall through to text */

  }

  try {

    const text = await readText();

    if (text && term) {

      // term.paste triggers onData -> write_session (respects 1 MiB cap, A-G11-4).

      term.paste(text);

    }

  } catch (err) {

    term?.write(`\r\n\x1b[31m${t("terminal.clipboardError", { message: String(err) })}\x1b[0m\r\n`);

  }

}

async function copySelection() {

  await doCopy();

  closeMenu();

}

async function pasteFromClipboard() {

  await doPaste();

  closeMenu();

}

function openSearchFromMenu() {

  closeMenu();

  openSearch();

}

function clearScreen() {

  term?.clear();

  closeMenu();

}

/** A-G03-1/A-G03-2: intercept Ctrl+F / copy / paste via xterm's custom key

 * handler so they work when the terminal has focus (a DOM listener on the

 * container misses keys captured by xterm's internal textarea). Returns true

 * to let the key reach the PTY, false to swallow it. */

/** b4: payload arm for the Ctrl+/ fix — legacy 0x1F by default, kitty

 * CSI-u for the handtest A/B (see onTermCustomKey). */

const CTRL_SLASH_CSI_U = false;



function onTermCustomKey(e: KeyboardEvent): boolean {

  // S8f (2026-08-28 VM retest): xterm calls this handler for BOTH keydown and

  // keyup. A keyup of "v" still carries ctrl/shift (V is usually released

  // first), so every combo below fired twice — Ctrl+Shift+V pasted the

  // clipboard TWICE. Actions here are press-only; let everything else through.

  if (e.type !== "keydown") {

    return true;

  }

  const mod = e.ctrlKey || e.metaKey;

  const key = e.key.toLowerCase();

  // 10e (B-08): Shift+Escape is the keyboard exit from the terminal — bare

  // Tab must stay PTY input (completion), so keyboard users need one combo

  // that lifts focus back to the app chrome (the active tab in the bar).

  if (e.shiftKey && !mod && key === "escape") {

    e.preventDefault();

    document.querySelector<HTMLElement>(".tabbar .tab.active .tab-main")?.focus();

    return false;

  }

  // Ctrl/Cmd+Shift+C / Ctrl/Cmd+Shift+V: copy/paste (A-G03-2). Never reach

  // the PTY.

  if (mod && e.shiftKey && key === "c") {

    e.preventDefault();

    void doCopy();

    return false;

  }

  if (mod && e.shiftKey && key === "v") {

    e.preventDefault();

    void doPaste();

    return false;

  }

  // PP r8 (user request 2026-09-03): bare Ctrl+C/V take over copy/paste

  // (Windows Terminal semantics). Ctrl+C copies ONLY when a selection

  // exists — with no selection it must still reach the PTY as SIGINT (the

  // only way to interrupt a running process). Ctrl+V always pastes; the

  // old literal ^V echo had no terminal value.

  if (mod && !e.shiftKey && !e.altKey && key === "c" && term?.hasSelection()) {

    e.preventDefault();

    void doCopy();

    return false;

  }

  if (mod && !e.shiftKey && !e.altKey && key === "v") {

    e.preventDefault();

    void doPaste();

    return false;

  }

  // Ctrl/Cmd+F opens search (A-G03-1).

  if (mod && key === "f") {

    e.preventDefault();

    openSearch();

    return false;

  }

  // b4 (user feedback 2026-09-22): Ctrl+/ never reaches the PTY — xterm 6.0's

  // legacy keymap has no ctrl-only entry for '/' (keyCode 191), so the key is

  // silently dropped (result.key undefined → onData never fires) and codex's

  // btw↔main toggle (toggle_side_conversation = ctrl('/')) was dead in

  // Workbench. Send the bytes ourselves. Default payload is the legacy C0.US

  // (0x1F): codex's parser auto-aliases it when only the ctrl('/') default

  // binding exists, and upstream xterm 7.0 (PR #5515) settled on 0x1F too.

  // Flip CTRL_SLASH_CSI_U for the kitty CSI-u arm of the handtest A/B.

  if (mod && !e.shiftKey && !e.altKey && (key === "/" || e.code === "Slash")) {

    e.preventDefault();

    const sid = sessionId.value;

    if (sid) {

      enterLivePromptForInput();

      const bytes = CTRL_SLASH_CSI_U

        ? Array.from(new TextEncoder().encode("[47;5u"))

        : [0x1f];

      writeSession(sid, bytes).catch(() => {});

    }

    return false;

  }

  // G-17: pane navigation + Ctrl+Shift+W close are handled by the WINDOW-level

  // capture handler in App.vue (runs before the terminal sees the key); the

  // xterm handler keeps only the terminal-specific bindings.

  // Esc closes the search overlay.

  if (e.key === "Escape" && searchOpen.value) {

    e.preventDefault();

    closeSearch();

    return false;

  }

  return true;

}

function onTerminalClick() {

  if (ctxMenu.value) ctxMenu.value = null;

  if (splitPicker.value) splitPicker.value = null;

}

// S1.3: persistent truncation notice (setup-top-level so the template can see

// it; the terminal-flow note below marks the point in the scrollback).

const streamTruncated = computed(() => store.paneStreamMeta[props.paneId]?.truncated ?? false);

const streamTruncatedBytes = computed(

  () => store.paneStreamMeta[props.paneId]?.truncatedBytes ?? 0

);

// Number of chunks this Terminal has written to the xterm; advances by

// streamCursor (not array length, which freezes once the rolling window is

// full). Shared by the stream watcher and rebuildTerminal.

let consumed = 0;

function createView(host: HTMLElement) {
  stickyCell = null; // 2.1.9 T4: re-derive from the new font/renderer

  stickyCellAt = 0;

  term = new Terminal(terminalOptions());

  fit = new FitAddon();

  term.loadAddon(fit);

  term.open(host);
  installTerminalProtocolHandlers(term);
  // A rebuilt view has a new viewport and starts a fresh ownership epoch.
  scrollOwnership = createScrollOwnership();
  altScreenDetector = createAltScreenDetector();
  attachTerminalWheelListener();
  attachCodexMouseSelection();

  writeWelcomeCard();

  const target = term;
  target.onData(data => {
    if (target !== term || displayFailure.value || replaying) return;
    if (pendingBatch && isTerminalGeneratedInput(data) && !/^\x1b\[[IO<]/.test(data)) {
      // A fault can happen between two responses in the same xterm write.
      // Skip only the prefix already forwarded, including repeated queries.
      if (replyIndex++ < pendingBatch.replies) return;
      pendingBatch.replies++;
    }
    onTermData(data);
  });
  target.attachCustomKeyEventHandler(event =>
    target === term && !displayFailure.value && !replaying && onTermCustomKey(event),
  );

  term.onSelectionChange(onSelectionChange);

  mountWebgl();

  mountSearch();
  fitGrid();
  return target;
}

onMounted(() => {
  createView(container.value!);
  termCols.value = term?.cols ?? 80;

  resizeObserver = new ResizeObserver(() => scheduleResize("observer"));

  if (container.value) resizeObserver.observe(container.value);

  window.addEventListener("resize", onWindowResize);
  window.addEventListener("focus", refreshVisibleTerminal);
  document.addEventListener("visibilitychange", refreshVisibleTerminal);

  // B-05 (fix F1, remount case): a Terminal that mounts onto an

  // ALREADY-running pane (pane restructure remount) gets no state

  // transition, so sync immediately.

  if (pane.value?.sessionState === "running") doResize("mount");

  // B-05 手测十三轮 → 2.1.9 O9-反馈 r2 (2026-09-02): the first-frame veil on a

  // NEWLY created tab was REMOVED — the term is brand new (no stale grid to

  // cover) and the fade read as a loading animation on every new agent pane

  // (手测反馈 #4). The starting→running resize hop keeps its own veil via

  // doResize("running"); only re-SHOWS of an already-rendered term veil.

  // B-05 (fix F3): self-heal tick. The size mismatch shows up randomly (no

  // reproducible trigger), so convergence cannot rely on user-driven resize

  // events. While live + visible, re-check every 2s; already converged is a

  // zero-IPC no-op, drift or a failed send triggers one resend.

  healTimer = window.setInterval(() => {

    if (sessionLive.value && visible.value) doResize();

  }, 2000);

  // Re-fit when this tab becomes the active (visible) view. v-show toggles

  // display:none; xterm does not repaint automatically on re-display, which

  // leaves a blank screen while the buffer/session stay intact. Force a full

  // viewport repaint after the re-fit.

  // A term that MOUNTS already-visible has been shown (fresh render, no

  // veil); one that mounts hidden veils its first real show.

  let shownBefore = visible.value;
  let lastShow = -Infinity;
  watch(visible, (shown, _, onCleanup) => {
    if (!shown) {
      flushMouseReports();
      cancelWheelCheck();
      return;
    }
    const now = performance.now();
    let releaseTimer = 0;
    if (shownBefore && now - lastShow > veilGrace() + 160) {
      veilHold(veilGrace());
      const generation = veilGen;
      releaseTimer = window.setTimeout(() => veilRelease(generation), veilGraceMs + 160);
    }
    shownBefore = true;
    lastShow = now;
    const frame = requestAnimationFrame(() => {
      if (!visible.value || !term) return;
      doResize("show");
      refreshView();
    });
    onCleanup(() => {
      cancelAnimationFrame(frame);
      window.clearTimeout(releaseTimer);
      if (veilFailsafe !== null) window.clearTimeout(veilFailsafe);
      veilFailsafe = null;
      ++veilGen;
      veilOn.value = false;
      veilFading.value = false;
    });
  });

  // G-04 (Step 17, A-G04-2): apply the effective theme to the EXISTING xterm -

  // only its options change, never a rebuild / session / PTY.

  // B0 (2026-09-16): addon-webgl 0.19 keeps pre-switch cells in the OLD

  // palette after an options.theme change — its glyph atlas and row-dirty

  // tracking don't repaint existing content, and refresh() doesn't reach it

  // (user screenshot: dark bands of pre-switch output inside a light

  // viewport while new writes painted correctly; DOM renderer unaffected).

  // Recreating the addon rebuilds the atlas against the new theme; the

  // session/PTY are untouched and disposal falls back to DOM mid-flight

  // exactly like the context-loss path (A-G06-2).

  watch(effectiveTheme, (eff) => {

    if (!term) return;

    term.options.theme = terminalTheme(eff);

    if (webgl) {

      store.logRendererEvent("theme_remount", "ok", `webgl|eff=${eff}`);

      webgl.dispose();

      webgl = null;

      mountWebgl();

    }

    refreshView();

  });

  // G-17 / S1.3: stream the store-owned output buffer (replay what is already

  // there, then append live). The store now uses a ROLLING window (oldest

  // chunks dropped to stay within budget), so advancing by array length breaks:

  // once the window is full the length never changes and the terminal would

  // freeze. Advance by the monotonic streamCursor instead; computeDisplayFrom

  // re-anchors past any dropped head. New chunks are written as ONE batch per

  // flush. Remounts never re-open the session.

  watch(

    () => store.streamCursor[props.paneId] ?? 0,

    drainStream,

    { immediate: true }

  );

  // Session end hint: the STORE finalizes the pane state from the channel; this

  // view just reflects it (G-09: Workbench-written helper text follows locale).

  watch(

    () => pane.value?.sessionState,

    (st, prev) => {

      if (!prev || st === prev) return;

      // B-05 (fix F1): the moment the backend accepts the session, sync the

      // fitted grid to the PTY immediately (bypassing the debounce). Until

      // the first resize lands the PTY runs at the 80×24 spawn default while

      // xterm shows the fitted width — every readline/TUI redraw then lands

      // on the wrong columns (long-input overwrite).

      if (st === "running") doResize("running");

      if (st === "exited" || st === "disconnected") {

        const exit = pane.value?.exit;

        term?.write(

          `\r\n\x1b[90m[${t("terminal.exited")}: ${exit?.reason ?? st}${exit?.exitCode != null ? `, code ${exit.exitCode}` : ""}]\x1b[0m\r\n`

        );

      } else if (st === "failed") {

        term?.write(`\r\n\x1b[31m${t("terminal.openFailed", { code: "AISC_ERR_SESSION_FAILED" })}\x1b[0m\r\n`);

      }

    }

  );

  // S1.3 (F-A04) 手测反馈 (2026-09-21): the in-stream truncation note was
  // re-written on every remount of a long session (immediate watch) and the
  // user asked it gone — the truncation-banner button carries the signal and
  // the dropped-bytes tooltip now, so the stream stays clean.

});

// O2 (opt-batch, D-11): "load earlier output" — the in-memory window dropped

// the head, but the Rust sidecar spools the FULL raw stream to disk. The

// corner chip is a button that pages the spool backwards. A loaded page is

// displayed by rebuilding the scrollback as [spool page | window tail]:

// the window alone can fill the whole scrollback (4MiB budget ≈ 50k rows),

// so rewriting the FULL window pushes the freshly loaded page out the top.

// `consumed` resets to the cursor so live streaming continues at the tail.

// View-local by design: a remount starts over from the window head (the

// default replay), per spec.

const LOAD_EARLIER_STEP = 1024 * 1024; // raw bytes per click

const loadEarlierBusy = ref(false);

const loadEarlierDone = ref(false); // reached the beginning / spool unusable

let earliestShown = -1; // raw offset the display already covers

async function loadEarlier(): Promise<void> {

  const sid = sessionId.value;

  if (!sid || !term || loadEarlierBusy.value || loadEarlierDone.value) return;

  const head = store.paneStreamMeta[props.paneId]?.headOffset ?? -1;
  if (head < 0) {
    loadEarlierDone.value = true; // no spool anchor — nothing to page back to
    return;
  }
  if (earliestShown < 0) earliestShown = head;
  if (earliestShown === 0) {
    loadEarlierDone.value = true;
    return;
  }

  loadEarlierBusy.value = true;

  try {

    const from = Math.max(0, earliestShown - LOAD_EARLIER_STEP);

    const page = await sessionReadSpool(sid, from, earliestShown - from);

    if (page.length === 0) {
      loadEarlierDone.value = true;
      return;
    }
    // 批 8 手测根因（二轮探针实锤）：窗口预算 4MiB(b64)≈3.1MB 原始流，铺满
    // 回滚上限（清屏前 50044 行）后，重建 [早期页|整窗] 的总行数必然超限，
    // xterm 从顶部截掉的恰是刚加载的早期页——画面等于没变。改为
    // [早期页 | 窗口尾部切片]：用早期页自身的行密度估算窗口尾的安全字节
    // 数，保不住的窗口中段留在 paneStreams/spool（重挂载恢复不受影响）。
    let u8 = linearizeSpoolPage(alignSpoolPage(b64ToUint8(page.bytes)));
    if (u8.length === 0) {
      console.warn("[load-earlier] page linearized to 0 bytes:", page.length);
      loadEarlierDone.value = true;
      return;
    }
    let pageLines = 0;
    for (let i = 0; i < u8.length; i++) if (u8[i] === 0x0a) pageLines++;
    const capRows = (term?.options?.scrollback ?? 1000) + (term?.rows ?? 30);
    // 页自身也可能超出回滚上限（bash 稠密输出 1MiB ≈ 10 万行）：保最早能
    // 放下的部分、裁掉页尾——用户的目标是读到开头，起点为 0 时顶部即
    // 对话最初的内容；保不住的更晚部分留在 spool（下次重挂载可恢复）。
    const fitRows = Math.max(1000, Math.floor(capRows * 0.8));
    if (pageLines > fitRows) {
      let cut = u8.length;
      let seen = 0;
      for (let i = 0; i < u8.length; i++) {
        if (u8[i] === 0x0a && ++seen >= fitRows) {
          cut = i + 1;
          break;
        }
      }
      u8 = u8.subarray(0, cut);
      pageLines = fitRows;
    }
    const bytesPerLine = pageLines >= 10 ? u8.length / pageLines : 64;
    const winChunks = store.paneStreams[props.paneId] ?? [];
    const winBytes = ((winChunks.reduce((n, c) => n + c.length, 0) / 4) | 0) * 3;
    // 窗口尾预算：总占用 ≤ 80% cap 且窗口尾 ≤ 50% cap（给早期页和活流留头寸）
    const maxWinRows = Math.max(200, Math.min(capRows * 0.5, capRows * 0.8 - pageLines - 400));
    let winTail: Uint8Array | null = null;
    if (winBytes > Math.floor(maxWinRows * bytesPerLine)) {
      const winU8 = decodeChunks(winChunks);
      let cut = winU8.length - Math.floor(maxWinRows * bytesPerLine);
      const nl = winU8.indexOf(0x0a, cut); // 切在行首，避免劈开序列
      if (nl >= 0 && nl < cut + 8192) cut = nl + 1;
      winTail = alignSpoolPage(winU8.subarray(cut));
    }
    term.clear();

    // 64 KiB slices: one huge write can stall the xterm parse loop.

    for (let i = 0; i < u8.length; i += 65536) {

      term.write(u8.subarray(i, Math.min(i + 65536, u8.length)));

    }

    if (winTail) term.write(winTail);
    else writeChunks(winChunks, false);

    consumed = store.streamCursor[props.paneId] ?? 0;

    earliestShown = page.start;

    if (page.eof || page.start === 0) loadEarlierDone.value = true;

    // Land on the first row of the freshly loaded page — the reading position.
    term.scrollToTop();

  } catch (err) {
    // 批 8 诊断: the silent swallow made "button does nothing" undebugable —
    // surface the reason, then stop offering the button.
    console.error("[load-earlier] failed:", err);
    useToastStore().push(
      `${t("terminal.loadEarlierFailed")}: ${String((err as { message?: string })?.message ?? err)}`,
      { kind: "error" },
    );
    loadEarlierDone.value = true;
  } finally {

    loadEarlierBusy.value = false;

  }

}

function formatBytes(bytes: number): string {

  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;

  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KiB`;

  return `${bytes} B`;

}

// G-06 (A-G06-3): settings-driven updates. renderer/font_family rebuild the

// view in place (session_id/PTY untouched); the other terminal options apply

// immediately. Deep watch so in-dialog edits preview live and reverts heal.

watch(

  () => settingsStore.doc?.terminal,

  (t, prev) => {

    if (!term || !t || displayFailure.value) return;

    if (t.renderer !== prev?.renderer || t.font_family !== prev?.font_family) {

      rebuildTerminal();

      return;

    }

    term.options.fontSize = t.font_size;

    term.options.lineHeight = t.line_height;

    term.options.letterSpacing = t.letter_spacing;

    term.options.scrollback = t.scrollback;

    term.options.smoothScrollDuration = t.smooth_scroll_duration;

  },

  { deep: true }

);

onBeforeUnmount(() => {
  cancelWriteDeadline();

  if (resizeObserver) resizeObserver.disconnect();

  if (resizeTimer !== null) window.clearTimeout(resizeTimer);

  if (healTimer !== null) window.clearInterval(healTimer);

  if (veilFailsafe !== null) window.clearTimeout(veilFailsafe);

  veilGen += 1; // invalidate any in-flight veil callbacks (review P1)

  veilOn.value = false;

  veilFading.value = false;

  window.removeEventListener("resize", onWindowResize);
  window.removeEventListener("focus", refreshVisibleTerminal);
  document.removeEventListener("visibilitychange", refreshVisibleTerminal);
  detachTerminalWheelListener();
  detachCodexMouseSelection?.();
  detachCodexMouseSelection = null;

  term?.dispose(); // disposes fit/webgl/search addons + custom key handler (03 §七)

  term = null;

  fit = null;

  webgl = null;

  searchAddon = null;

});

// S3.3: allow the app-level tab shortcut (Ctrl/Cmd+1..4) to move keyboard focus

// into this terminal so typing works immediately after switching.

defineExpose({

  focus: () => {

    term?.focus();

  },

});

</script>

<template>

  <div

    ref="container"

    class="terminal"
    :data-display-failure="displayFailure"

    :class="{ 'drop-target': dropActive }"

    @contextmenu="onContextMenu"

    @keydown="onTerminalKeydown"

    @click="onTerminalClick"

    @dragover="onDragOver"

    @dragleave="onDragLeave"

    @drop="onDrop"

  >

    <!-- O2 (D-11): the truncation chip became a RECOVERY button — the full

         stream is spooled on disk; click pages earlier output back in. Offered

         only while the session is live (the spool file is deleted with the

         registry entry once the exit is acknowledged). -->

    <button

      v-if="streamTruncated && sessionLive"

      class="truncation-banner"

      :disabled="loadEarlierBusy || loadEarlierDone"

      :title="t('terminal.outputTruncated', { bytes: formatBytes(streamTruncatedBytes) })"

      @click.stop="loadEarlier"

    >

      {{ loadEarlierDone ? t("terminal.noEarlierOutput") : t("terminal.loadEarlier") }}

    </button>

    <!-- B-05 手测十轮: DECLARATIVE resize veil (review P0 — an imperative

         createElement node carries no data-v scope attribute and matches no

         scoped rule). v-if keeps the node in the DOM exactly while the veil

         is on; .fading drives the fade-out transition. -->

    <div

      v-if="veilOn"

      class="resize-veil"

      :class="{ fading: veilFading }"

      aria-hidden="true"

      data-testid="resize-veil"

    ></div>

    <!-- B-05 手测 2: a full-screen TUI below the minimum width renders

         structural garbage — cover it with a widen-the-window hint instead.

         The session keeps running underneath; widening lifts the overlay

         and the final WINCH redraw lands at the readable size. -->

    <div

      v-if="narrowTui"

      class="narrow-overlay"

      data-testid="narrow-tui-overlay"

      role="status"

    >

      <p class="narrow-title">{{ t("terminal.narrowTui.title") }}</p>

      <p class="narrow-detail">

        {{ t("terminal.narrowTui.detail", { cols: termCols, min: NARROW_TUI_MIN_COLS, agent: leafSessionType }) }}

      </p>

    </div>

    <!-- G-03 search overlay -->

    <div v-if="searchOpen" class="search-overlay" @click.stop>

      <input

        ref="searchInput"

        v-model="searchTerm"

        :placeholder="t('terminal.searchPlaceholder')"

        @input="doSearch"

        @keydown.enter.prevent="searchNext"

        @keydown.shift.enter.prevent="searchPrev"

        @keydown.esc.prevent="closeSearch"

      />

      <button class="nav" :aria-label="t('terminal.searchPrev')" @click="searchPrev">↑</button>

      <button class="nav" :aria-label="t('terminal.searchNext')" @click="searchNext">↓</button>

      <button

        class="case"

        :class="{ active: caseSensitive }"

        :aria-label="t('terminal.searchCase')"

        @click="caseSensitive = !caseSensitive; doSearch()"

      >Aa</button>

      <span class="result" :class="{ empty: searchResult?.total === 0 }">

        {{

          searchResult && searchResult.total > 0

            ? t("terminal.searchResult", { current: searchResult.current + 1, total: searchResult.total })

            : t("terminal.searchNoResult")

        }}

      </span>

      <button class="close" aria-label="Close" @click="closeSearch">×</button>

    </div>

    <!-- G-11 context menu (10e: unified pop motion) -->

    <Transition name="pop">

    <div

      v-if="ctxMenu"

      class="ctx-menu"

      :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"

      @contextmenu.prevent

      @click.stop

    >

      <button :disabled="!canCopy" @click="copySelection">{{ t("terminal.copy") }}</button>

      <button :disabled="!sessionLive" @click="pasteFromClipboard">{{ t("terminal.paste") }}</button>

      <button @click="openSearchFromMenu">{{ t("terminal.search") }}</button>

      <button @click="clearScreen">{{ t("terminal.clear") }}</button>

      <!-- G-17: split this pane (choose a session type next); cc-switch panes

           are a config TUI and do not offer split -->

      <template v-if="!isCcSwitch">

        <span class="sep" />

        <button @click="openSplitPicker('horizontal', ctxMenu.x, ctxMenu.y)">

          {{ t("tabbar.menu.splitH") }}

        </button>

        <button @click="openSplitPicker('vertical', ctxMenu.x, ctxMenu.y)">

          {{ t("tabbar.menu.splitV") }}

        </button>

      </template>

    </div>

    </Transition>

    <!-- G-17: choose the session type for the new split pane -->

    <Transition name="pop">

    <div

      v-if="splitPicker"

      class="ctx-menu split-picker"

      :style="{ left: splitPicker.x + 'px', top: splitPicker.y + 'px' }"

      @contextmenu.prevent

      @click.stop

    >
      <SessionDirectory v-model="directory" />

      <span class="sep" />

      <button v-for="a in AGENTS" :key="a" @click="chooseSplitAgent(a)">

        {{ t(`tabbar.menu.${a}`) }}

      </button>


    </div>
    </Transition>

    <div
      v-if="displayFailure"
      class="display-failure"
      role="alert"
      @contextmenu.stop.prevent
      @keydown.stop
    >
      <p>{{ t("terminal.recoveryFailed") }}</p>
      <button @click="reloadDisplay">{{ t("terminal.reload") }}</button>
      <button :disabled="copyStatus === 'pending'" @click="copyDiagnostics">{{ t("terminal.copyDiagnostics") }}</button>
      <button :title="t('tabbar.closeTitle')" @click="store.removeTab(tabId)">{{ t("tabbar.closeVirtual") }}</button>
      <p v-if="copyStatus === 'copied'">{{ t("terminal.diagnosticsCopied") }}</p>
      <p v-if="copyStatus === 'failed'">{{ t("terminal.diagnosticsFailed") }}</p>
    </div>

  </div>

</template>

<style scoped>

.terminal {

  height: 100%;

  width: 100%;

  position: relative;

  /* B-05 手测五轮: while the TUI floor holds the grid at 60 cols inside a

   * narrower pane, the xterm screen is wider than this box — clip it, or it

   * leaks out past the narrow overlay into the neighbouring chrome. */

  overflow: hidden;

}

/* Stage 11 (11d): lightweight drop-target affordance while a workspace file

 * hovers over this pane (03 §6). */

.terminal :deep(.xterm-scrollable-element > .scrollbar.vertical:has(.slider:not([style*="height: 0px"]))) {
  opacity: 1;
  pointer-events: auto;
}

.display-failure {
  position: absolute;
  inset: 0;
  z-index: var(--z-overlay);
  overflow: auto;
  padding: 1em;
  background: var(--bg);
  color: var(--text);
}

.display-failure button {
  margin: 0 0.5em 0.5em 0;
  padding: 0.5em 1em;
  color: inherit;
  background: var(--surface-2);
  border: var(--border-w) solid var(--border);
  border-radius: var(--radius-sm);
  cursor: pointer;
}

.display-failure button:hover {
  background: var(--surface-hover);
}

.terminal.drop-target {

  outline: var(--focus-ring-width) dashed var(--accent);

  outline-offset: calc(-2 * var(--focus-ring-width));

}

/* S1.3 → O2 (D-11): the persistent truncation chip is now a "load earlier"

 * BUTTON (pages the on-disk spool backwards) — same muted corner pill, but

 * interactive: pointer events on, hover affordance, disabled state. */

.truncation-banner {

  position: absolute;

  top: 4px;

  /* O1 (D-11): 与 .pane-close（right 18-38px 带）错位，药丸不再压在 × 上。 */

  right: 48px;

  z-index: var(--z-overlay);

  padding: 1px 8px;

  font-size: var(--font-xs);

  color: var(--text-muted);

  opacity: 0.55;

  background: var(--surface-2);

  border: var(--border-w) solid var(--border);

  border-radius: var(--radius-sm);

  cursor: pointer;

}

.truncation-banner:hover:not(:disabled) {

  opacity: 1;

  color: var(--text-2);

  border-color: var(--border-strong);

}

.truncation-banner:disabled {

  cursor: default;

}

/* B-05 手测十轮: repaint veil (declarative node — carries the scoped

 * attribute, unlike the old imperative createElement one). Base state is

 * opaque with NO transition (re-pinning must be instant); .fading carries

 * the transition so only the fade-out animates. */

.resize-veil {

  position: absolute;

  inset: 0;

  z-index: 1;

  background: var(--bg);

  pointer-events: none;

  opacity: 1;

}

.resize-veil.fading {

  opacity: 0;

  /* --duration-slow (300ms) — matches VEIL_FADE_MS; the Explorer↔产物

   * cross-fade feel (手测十二轮). */

  transition: opacity var(--duration-slow) var(--ease);

}

/* B-05 手测 2: opaque cover for a TUI below its minimum readable width. */

.narrow-overlay {

  position: absolute;

  inset: 0;

  z-index: var(--z-overlay);

  display: flex;

  flex-direction: column;

  align-items: center;

  justify-content: center;

  gap: var(--space-2);

  padding: var(--space-4);

  text-align: center;

  background: var(--bg);

}

.narrow-title {

  margin: 0;

  font-size: var(--font-md);

  font-weight: 600;

  color: var(--text);

}

.narrow-detail {

  margin: 0;

  max-width: 40ch;

  font-size: var(--font-sm);

  color: var(--text-muted);

}

/* --- search overlay (top-right, above the terminal) --- */

.search-overlay {

  position: absolute;

  top: 8px;

  right: 12px;

  z-index: var(--z-menu);

  display: flex;

  align-items: center;

  gap: 4px;

  padding: 6px 8px;

  background: var(--surface-2);

  border: var(--border-w) solid var(--border-2);

  border-radius: var(--radius-md);

  box-shadow: var(--shadow-menu);

  font-size: var(--font-sm);

}

.search-overlay input {

  width: 140px;

  padding: 3px 6px;

  background: var(--surface-hover);

  color: var(--text-2);

  border: none;

  border-radius: var(--radius-sm);

  outline: none;

}

.search-overlay button {

  padding: 3px 6px;

  background: transparent;

  color: var(--text-2);

  border: none;

  border-radius: var(--radius-sm);

  cursor: pointer;

}

.search-overlay button:hover {

  background: var(--surface-hover);

}

.search-overlay button.case.active {

  color: var(--success);

}

.search-overlay .result {

  min-width: 42px;

  text-align: center;

  color: var(--text-muted);

}

.search-overlay .result.empty {

  color: var(--error);

}

/* --- context menu --- */

.ctx-menu {

  position: fixed;

  z-index: var(--z-overlay);

  display: flex;

  flex-direction: column;

  min-width: 140px;

  padding: 4px;

  background: var(--surface-2);

  border: var(--border-w) solid var(--border-2);

  border-radius: var(--radius-md);

  box-shadow: var(--shadow-menu);

}

.ctx-menu button {

  padding: 6px 12px;

  text-align: left;

  background: transparent;

  color: var(--text-2);

  border: none;

  border-radius: var(--radius-sm);

  cursor: pointer;

  font-size: var(--font-md);

  transition: background-color var(--duration-normal) var(--ease);

}

.ctx-menu button:hover:not(:disabled) {

  background: var(--surface-active);

}

.ctx-menu button:disabled {

  color: var(--text-muted);

  cursor: default;

}

.ctx-menu .sep {

  height: 1px;

  margin: 4px 8px;

  background: var(--surface-hover);

}

</style>

