import { expect, it } from "vitest";
import { canOpenAdminPath } from "./adminAccess";

it.each([
  [
    "warehouse",
    ["orders", "after-sales", "warehouses", "inventory", "production"],
    ["reviews", "finance", "knowledge"],
  ],
  [
    "support",
    ["orders", "after-sales", "support", "knowledge", "reviews"],
    ["inventory", "finance", "production"],
  ],
  [
    "finance",
    ["orders", "after-sales", "finance", "production"],
    ["support", "inventory", "products"],
  ],
  [
    "catalog",
    ["products", "categories", "reviews"],
    ["orders", "after-sales", "settings"],
  ],
  ["marketing", ["coupons"], ["orders", "after-sales", "products"]],
] as const)(
  "routes %s staff to their own workspaces and eligible related records",
  (permission, visible, hidden) => {
    expect(canOpenAdminPath("/admin", [permission])).toBe(true);
    for (const section of visible)
      expect(canOpenAdminPath(`/admin/${section}`, [permission])).toBe(true);
    for (const section of hidden)
      expect(canOpenAdminPath(`/admin/${section}`, [permission])).toBe(false);
  },
);
