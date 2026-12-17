import { describe, expect, it } from "vitest";
import { ADVANCED_NAV_ITEMS, ALL_NAV_ITEMS, getNavItem, NAV_ITEMS } from "./navigation";

describe("sidebar navigation", () => {
  it("keeps the five operational pages as the primary workflow", () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual([
      "/dashboard",
      "/device-setup",
      "/control-robot",
      "/lerobot-record",
      "/recordings",
    ]);
  });

  it("keeps the operator guide as the final sidebar item", () => {
    expect(ADVANCED_NAV_ITEMS.at(-1)?.href).toBe("/guide");
    expect(ALL_NAV_ITEMS.at(-1)?.href).toBe("/guide");
    expect(getNavItem("/guide")?.label).toBe("Guide");
  });

  it("does not expose the consolidated standalone simulation page", () => {
    expect(ALL_NAV_ITEMS.some((item) => item.href === "/simulation")).toBe(false);
  });
});
