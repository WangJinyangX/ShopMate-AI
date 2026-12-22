const required: Record<string, string[]> = {
  products: ["catalog"],
  categories: ["catalog"],
  inventory: ["warehouse"],
  warehouses: ["warehouse"],
  orders: ["warehouse", "support", "finance"],
  "after-sales": ["warehouse", "support", "finance"],
  finance: ["finance"],
  coupons: ["marketing"],
  reviews: ["catalog", "support"],
  support: ["support"],
  knowledge: ["support"],
  production: ["settings", "finance", "warehouse"],
  settings: ["settings"],
};

export function canOpenAdminPath(path: string, permissions: string[]) {
  const section = path.split("/")[2] ?? "";
  return (
    !required[section] ||
    required[section].some((permission) => permissions.includes(permission))
  );
}
