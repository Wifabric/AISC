/**
 * i18n 键使用检查（retro：R10 删除 per-model 路由编辑器后，8 个键失去引用但
 * 无人报警——`dictionaries.test.ts` 只校验 zh/en 键集与占位符，不校验使用）。
 *
 * 判定规则：
 *   1. 键的完整字面量出现在 src 某处（`"common.close"` / `'common.close'` / `` `common.close` ``）；
 *   2. 或某个前缀以字符串字面量 + `.` 的形式出现，覆盖模板字面量家族
 *      （`t(` + `` `tabbar.menu.${a}` `` + `)`）与 `"ccswitch." + name` 拼接。
 * 语料排除 `src/i18n/`（字典自身）与 `__tests__`，避免键「自己使用自己」。
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { enUS } from "../en-US";
import { zhCN } from "../zh-CN";

const SRC = join(__dirname, "..", "..");

function collectSource(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === "__tests__") continue;
      if (full === join(SRC, "i18n")) continue; // 字典自身不算使用
      collectSource(full, out);
    } else if (/\.(ts|vue)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** 未被引用的键（导出以便单测规则本身）。 */
export function unusedKeys(corpus: string, keys: string[]): string[] {
  return keys.filter((key) => {
    const parts = key.split(".");
    for (let i = parts.length; i >= 1; i--) {
      const lit = escapeRe(parts.slice(0, i).join("."));
      const pattern = i === parts.length
        ? `["'\`]${lit}["'\`]`
        : `["'\`]${lit}\\.`;
      if (new RegExp(pattern).test(corpus)) return false;
    }
    return true;
  });
}

describe("i18n key usage (no dead keys)", () => {
  it("使用规则：完整字面量、模板家族、前缀拼接、死键", () => {
    const corpus = [
      't("leaf.key")',
      't(`family.${a}`)',
      '"concat." + name',
    ].join("\n");
    expect(unusedKeys(corpus, ["leaf.key", "family.one", "family.two"])).toEqual([]);
    expect(unusedKeys(corpus, ["concat.alpha"])).toEqual([]);
    expect(unusedKeys(corpus, ["dead.key"])).toEqual(["dead.key"]);
    expect(unusedKeys('t("family")', ["family.child"])).toEqual(["family.child"]);
  });

  it("字典里每个键都被 src 引用（zh-CN）", () => {
    const corpus = collectSource(SRC)
      .map((f) => readFileSync(f, "utf8"))
      .join("\n");
    expect(unusedKeys(corpus, Object.keys(zhCN))).toEqual([]);
  });

  it("字典里每个键都被 src 引用（en-US）", () => {
    const corpus = collectSource(SRC)
      .map((f) => readFileSync(f, "utf8"))
      .join("\n");
    expect(unusedKeys(corpus, Object.keys(enUS))).toEqual([]);
  });
});
