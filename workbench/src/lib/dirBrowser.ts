/**
 * Directory-browser path helpers (preview.5 R9). Shared by the DirBrowser
 * component so the navigation math stays in one place and is unit-tested.
 *
 * Paths are opaque strings in either space the browser supports:
 *  - absolute remote ("/", "/home/u", "C:/") — root is a real prefix;
 *  - workspace-relative ("" = root) — root is empty, children have no "/".
 */

export function childPath(cwd: string, name: string): string {
  if (cwd === "") return name;
  return cwd.endsWith("/") ? `${cwd}${name}` : `${cwd}/${name}`;
}

export function rootLabelOf(root: string): string {
  if (root === "") return "⌂";
  if (root === "/") return "/";
  return root.split("/").filter(Boolean).pop() ?? "/";
}

/** Parent of `cwd` clamped to `root`; null when already at the root. */
export function parentWithin(root: string, cwd: string): string | null {
  if (cwd === root) return null;
  const trimmed = cwd.replace(/\/+$/, "");
  const idx = trimmed.lastIndexOf("/");
  return idx <= 0 ? root : trimmed.slice(0, idx);
}

export function crumbsOf(root: string, cwd: string): { label: string; path: string }[] {
  const rel = cwd.slice(root.length).replace(/^\/+|\/+$/g, "");
  const segs = rel ? rel.split("/").filter(Boolean) : [];
  const out = [{ label: rootLabelOf(root), path: root }];
  for (const s of segs) {
    out.push({ label: s, path: childPath(out[out.length - 1].path, s) });
  }
  return out;
}
