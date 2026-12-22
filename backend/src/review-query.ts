import type { DatabaseSync } from "node:sqlite";
import type { PublicReviews, Review } from "../../shared/domain/types";

// Keep list filters and published reviews aligned with shared/domain/reviews.ts.
export const reviewStateSql = `CASE
  WHEN json_extract(biz_reviews.data,'$.deleted')=1 THEN 'deleted'
  ELSE coalesce((
    SELECT CASE
      WHEN i.refunded_quantity>=i.quantity THEN 'refunded'
      WHEN json_extract(biz_reviews.data,'$.hidden')=1 THEN 'hidden'
      ELSE 'visible' END
    FROM order_items i JOIN biz_orders o ON o.key=i.order_id
    WHERE i.id=json_extract(biz_reviews.data,'$.orderItemId')
      AND i.order_id=biz_reviews.order_id AND i.product_id=biz_reviews.product_id
      AND o.user_id=biz_reviews.user_id
  ),'history') END`;

export function queryPublicReviews(
  sql: DatabaseSync,
  productId: string,
  requestedPage: number,
): PublicReviews {
  const from = `FROM biz_reviews WHERE product_id=? AND (${reviewStateSql})='visible'`;
  const summary = sql
    .prepare(
      `SELECT count(*) AS total,coalesce(round(avg(json_extract(data,'$.rating')),1),0) AS averageRating ${from}`,
    )
    .get(productId) as { total: number; averageRating: number };
  const pages = Math.max(1, Math.ceil(summary.total / 10));
  const page = Math.min(
    Number.isSafeInteger(requestedPage) && requestedPage > 0
      ? requestedPage
      : 1,
    pages,
  );
  const rows = sql
    .prepare(
      `SELECT data, (SELECT name FROM accounts WHERE id=biz_reviews.user_id) AS author
       ${from} ORDER BY created_at DESC,key DESC LIMIT 10 OFFSET ?`,
    )
    .all(productId, (page - 1) * 10) as {
    data: string;
    author: string | null;
  }[];
  const items = rows.map(({ data, author }) => {
    const review = JSON.parse(data) as Review;
    return {
      id: review.id,
      displayName: `${Array.from(author ?? "用户")[0]}**`,
      rating: review.rating,
      content: review.content,
      createdAt: review.createdAt,
    };
  });
  return { ...summary, page, pages, items };
}
