import { checkVersion } from "./versions";
import type { ShopApi } from "../../shared/domain/api";
import { reviewState } from "../../shared/domain/reviews";
import { isActiveAfterSale, type CouponInput } from "../../shared/domain/types";
import {
  admin,
  id,
  now,
  ownedOrder,
  requireThat,
  transact,
  userId,
} from "./repository";

export const marketingApi: Pick<
  ShopApi,
  | "saveCoupon"
  | "claimCoupon"
  | "toggleCoupon"
  | "submitReview"
  | "deleteReview"
  | "moderateReview"
> = {
  async saveCoupon(input) {
    await transact((db) => {
      admin();
      requireThat(input.discount < input.threshold, "减免额须小于门槛");
      const start = Date.parse(input.claimStartsAt),
        end = Date.parse(input.claimEndsAt),
        from = Date.parse(input.validFrom),
        until = Date.parse(input.validUntil);
      requireThat(
        start < end && from < until && end <= until,
        "领取与使用时间范围无效，领取截止不能晚于使用截止",
      );
      const old = db.coupons.find((c) => c.id === input.id);
      if (old) checkVersion(old, input.version);
      const value: CouponInput = {
        version: (old?.version ?? (old ? 1 : 0)) + 1,
        id: input.id,
        name: input.name.trim(),
        threshold: input.threshold,
        discount: input.discount,
        totalLimit: input.totalLimit,
        active: input.active,
        claimStartsAt: input.claimStartsAt,
        claimEndsAt: input.claimEndsAt,
        validFrom: input.validFrom,
        validUntil: input.validUntil,
      };
      requireThat(!input.id || old, "优惠券不存在");
      if (old && db.couponClaims.some((c) => c.couponId === old.id)) {
        requireThat(
          (
            [
              "name",
              "threshold",
              "discount",
              "claimStartsAt",
              "claimEndsAt",
              "validFrom",
              "validUntil",
              "totalLimit",
            ] as const
          ).every((key) => old[key] === value[key]),
          "已有领取记录的优惠券只能启停，请新建其他优惠券",
        );
        old.active = input.active;
        old.version = value.version;
      } else if (old) Object.assign(old, value);
      else db.coupons.unshift({ ...value, id: id("coupon-") });
    });
  },
  async claimCoupon(couponId) {
    await transact((db) => {
      const uid = userId(),
        coupon = db.coupons.find((c) => c.id === couponId);
      const current = Date.now();
      requireThat(
        coupon &&
          coupon.active &&
          Date.parse(coupon.claimStartsAt) <= current &&
          current < Date.parse(coupon.claimEndsAt) &&
          current < Date.parse(coupon.validUntil),
        "优惠券不在可领取时间或已停用",
      );
      requireThat(
        !db.couponClaims.some(
          (c) => c.couponId === couponId && c.userId === uid,
        ),
        "每人每券限领一次",
      );
      requireThat(
        db.couponClaims.filter((c) => c.couponId === couponId).length <
          coupon.totalLimit,
        "优惠券已领完",
      );
      db.couponClaims.push({
        id: id("claim-"),
        userId: uid,
        couponId,
        claimedAt: now(),
        status: "available",
      });
    });
  },
  async toggleCoupon(couponId, active, version) {
    await transact((db) => {
      admin();
      const coupon = db.coupons.find((c) => c.id === couponId);
      requireThat(coupon, "优惠券不存在");
      checkVersion(coupon, version);
      coupon.active = active ?? !coupon.active;
      coupon.version = (coupon.version ?? 1) + 1;
    });
  },
  async submitReview(input) {
    await transact((db) => {
      const order = ownedOrder(db, input.orderId);
      const line = order.items.find((i) => i.id === input.orderItemId);
      requireThat(
        order.status === "completed" &&
          line &&
          line.refundedQuantity < line.quantity,
        "只有已收货且未全部退款的购买记录可以评价",
      );
      requireThat(
        !db.afterSales.some(
          (s) => s.orderId === order.id && isActiveAfterSale(s.status),
        ),
        "售后处理中暂不可评价",
      );
      requireThat(
        !db.reviews.some(
          (r) => r.orderId === order.id && r.orderItemId === line.id,
        ),
        "每个购买条目只能评价一次",
      );
      db.reviews.unshift({
        ...input,
        content: input.content.trim(),
        userId: userId(),
        id: id("review-"),
        productId: line.productId,
        createdAt: now(),
        hidden: false,
        deleted: false,
      });
    });
  },
  async deleteReview(reviewId) {
    await transact((db) => {
      const review = db.reviews.find(
        (r) => r.id === reviewId && r.userId === userId(),
      );
      requireThat(review, "评价不存在或不属于当前用户");
      review.deleted = true;
    });
  },
  async moderateReview(reviewId, hidden) {
    await transact((db) => {
      admin();
      const review = db.reviews.find((r) => r.id === reviewId);
      requireThat(review && !review.deleted, "评价不存在或已被用户删除");
      const state = reviewState(db.orders, review);
      requireThat(
        state === "visible" || state === "hidden",
        "评价仅保留历史，不能恢复或隐藏公开展示",
      );
      review.hidden = hidden;
    });
  },
};
