import type { Database, Message } from "../../../shared/domain/types";
import { HttpError } from "../errors";
import { tokenize } from "./ai-retrieval";
import { warehouseAvailability } from "../warehouse-stock";
import {
  addressProvince,
  deliveryProvinces,
} from "../../../shared/domain/delivery-province";

export function shoppingIntent(question: string, previous?: Message) {
  let deliveryProvince: string | undefined;
  const destination =
    question.match(
      /(?:寄到|送到|发到|配送到|收货地是|收货地址在)\s*([\p{Script=Han}]{2,30})/u,
    )?.[1] ??
    question.match(
      /(?:^|[，。；\s])([\p{Script=Han}]{2,8}(?:省|自治区|市))\s*收货/u,
    )?.[1];
  if (destination) {
    const province = addressProvince({ region: destination });
    if (deliveryProvinces.some((entry) => entry === province))
      deliveryProvince = province;
  }
  const selecting = /推荐|挑选|选购|想买/.test(question);
  const comparing = /对比|比较/.test(question);
  const budgetAmount =
    question.match(
      /预算\s*(?:是|为|约|在)?\s*(?:[¥￥]?\s*\d{1,7}(?:\.\d{1,2})?\s*(?:元|块)?\s*[-~–—至到]\s*)?[¥￥]?\s*(\d{1,7}(?:\.\d{1,2})?)(?![\d.])/u,
    )?.[1] ??
    question.match(
      /(?:不超过|最多|最高)\s*[¥￥]?\s*(\d{1,7}(?:\.\d{1,2})?)\s*(?:元|块)/u,
    )?.[1] ??
    question.match(
      /(?<![\d.])(\d{1,7}(?:\.\d{1,2})?)\s*(?:元|块)\s*(?:以内|以下|封顶)/u,
    )?.[1] ??
    (previous?.replyKind === "clarify" && previous.text.includes("预算")
      ? question.match(
          /^\s*[¥￥]?\s*(\d{1,7}(?:\.\d{1,2})?)\s*(?:元|块)?[。！!\s]*$/u,
        )?.[1]
      : undefined);

  return {
    deliveryProvince,
    selecting,
    comparing,
    statedBudget:
      budgetAmount === undefined
        ? undefined
        : Math.round(Number(budgetAmount) * 100),
  };
}

// When the model omits focus, honor explicit field lists, never a negated or partial match.
export function requestedDetailFields(question: string) {
  const fields = {
    用途: "description",
    描述: "description",
    材质: "material",
    材料: "material",
    价格: "price",
    单价: "price",
    库存: "stock",
    可售库存: "stock",
  } as const;
  for (const clause of question.split(/[,，。；;！!？?\n]/)) {
    const marker = clause.search(/[只仅]/);
    if (marker < 0 || /[不别勿非没无]/.test(clause.slice(0, marker))) continue;
    const labels = clause
      .slice(marker)
      .replace(
        /^[只仅](?:需要|想|需|要)?(?:告诉我|了解|知道|显示|提供|查看|查询|回答|问|看|查|说)?/,
        "",
      )
      .replace(/(?:就好|即可)$/, "")
      .split(/和|与|及|、/)
      .map((label) => label.trim());
    if (
      labels.every((label): label is keyof typeof fields =>
        Object.hasOwn(fields, label),
      )
    )
      return labels.map((label) => fields[label]);
  }
}

export function availableBySku(db: Database, deliveryProvince?: string) {
  const quantities = warehouseAvailability(
    db,
    undefined,
    deliveryProvince ? { region: deliveryProvince } : undefined,
  );
  const totals = new Map<string, number>();
  for (const row of db.warehouseStocks!) {
    const quantity = quantities.get(row.id);
    if (quantity !== undefined)
      totals.set(row.skuId, (totals.get(row.skuId) ?? 0) + quantity);
  }
  return totals;
}

export function publicProduct(
  db: Database,
  productId: string,
  available: ReadonlyMap<string, number>,
  cap?: number,
) {
  const p = db.products.find((p) => p.id === productId && p.active);
  if (!p) throw new HttpError(404, "商品不存在或已下架");
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    material: p.material,
    skus: p.skus
      .filter((sku) => cap === undefined || isEligible(sku, available, cap))
      .map((s) => ({
        id: s.id,
        name: s.name,
        price: s.price,
        availableStock: available.get(s.id) ?? 0,
      })),
  };
}

function isEligible(
  sku: { id: string; price: number },
  available: ReadonlyMap<string, number>,
  cap?: number,
) {
  return (
    (available.get(sku.id) ?? 0) > 0 && (cap === undefined || sku.price <= cap)
  );
}

export function searchProducts(
  db: Database,
  query: string,
  maxPrice?: number,
  deliveryProvince?: string,
) {
  const search = query
    .replace(/推荐|商品|一些|帮我|想买|有没有|家居好物/g, "")
    .toLowerCase();
  const terms = [
    ...new Set([
      ...(search.match(/[\p{Script=Han}]+|[\p{L}\p{N}]+/gu) ?? []),
      // Reuse knowledge segmentation without introducing single-character matches.
      ...tokenize(search)
        .split(" ")
        .filter((term) => term.length > 1),
    ]),
  ];
  const available = availableBySku(db, deliveryProvince);
  const categories = new Map(db.categories.map((c) => [c.id, c.name]));
  return db.products
    .filter(
      (p) =>
        p.active && p.skus.some((sku) => isEligible(sku, available, maxPrice)),
    )
    .map((p) => ({
      p,
      score: terms.reduce(
        (n, t) =>
          n +
          ([
            p.name,
            p.subtitle,
            p.description,
            p.material,
            categories.get(p.categoryId) ?? "",
          ]
            .join(" ")
            .toLowerCase()
            .includes(t)
            ? 1
            : 0),
        0,
      ),
    }))
    .filter((x) => !terms.length || x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 5)
    .map(({ p }) => publicProduct(db, p.id, available, maxPrice));
}
