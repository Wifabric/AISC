/**
 * dirBrowser path helpers (preview.5 R9): the navigation math shared by the
 * DirBrowser component across two path spaces — absolute remote and
 * workspace-relative ("" = root). The relative case is where a naive
 * leading-"/" join breaks, so it gets explicit coverage.
 */
import { describe, expect, it } from "vitest";
import { childPath, crumbsOf, parentWithin, rootLabelOf } from "../dirBrowser";

describe("childPath", () => {
  it("joins into a rooted absolute cwd", () => {
    expect(childPath("/home/u", "proj")).toBe("/home/u/proj");
  });
  it("joins into a workspace-relative cwd without a leading slash", () => {
    expect(childPath("", "src")).toBe("src");
    expect(childPath("src", "lib")).toBe("src/lib");
  });
  it("strips a trailing slash before joining", () => {
    expect(childPath("/home/u/", "proj")).toBe("/home/u/proj");
  });
});

describe("rootLabelOf", () => {
  it("labels the workspace root with a home glyph", () => {
    expect(rootLabelOf("")).toBe("⌂");
  });
  it("labels the filesystem root as /", () => {
    expect(rootLabelOf("/")).toBe("/");
  });
  it("labels a named root by its basename", () => {
    expect(rootLabelOf("/home/u")).toBe("u");
  });
});

describe("parentWithin", () => {
  it("returns null at the root", () => {
    expect(parentWithin("/", "/")).toBeNull();
    expect(parentWithin("", "")).toBeNull();
  });
  it("climbs absolute paths to the parent", () => {
    expect(parentWithin("/", "/a")).toBe("/");
    expect(parentWithin("/", "/a/b")).toBe("/a");
    expect(parentWithin("/home/u", "/home/u/proj")).toBe("/home/u");
  });
  it("climbs workspace-relative paths without a leading slash", () => {
    expect(parentWithin("", "src")).toBe("");
    expect(parentWithin("", "src/lib")).toBe("src");
  });
});

describe("crumbsOf", () => {
  it("builds absolute crumbs from the root", () => {
    expect(crumbsOf("/", "/a/b")).toEqual([
      { label: "/", path: "/" },
      { label: "a", path: "/a" },
      { label: "b", path: "/a/b" },
    ]);
  });
  it("builds workspace-relative crumbs from the ⌂ root", () => {
    expect(crumbsOf("", "src/lib")).toEqual([
      { label: "⌂", path: "" },
      { label: "src", path: "src" },
      { label: "lib", path: "src/lib" },
    ]);
  });
  it("renders only the root crumb at the root", () => {
    expect(crumbsOf("", "")).toEqual([{ label: "⌂", path: "" }]);
  });
});
