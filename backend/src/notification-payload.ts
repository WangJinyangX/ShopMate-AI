import { z } from "zod";

const id = z.string().refine((value) => value.trim().length > 0);
export const notificationPayload = z
  .strictObject({
    userId: id,
    text: z
      .string()
      .max(1000)
      .refine((value) => value.trim().length > 0),
    orderId: id.optional(),
    afterSaleId: id.optional(),
    conversationId: id.optional(),
    actionMessageId: id.optional(),
  })
  .refine(
    (value) =>
      (!value.actionMessageId || value.conversationId) &&
      (!value.afterSaleId || value.orderId) &&
      !(value.conversationId && value.orderId),
  );

export function parseNotification(raw: string) {
  try {
    return notificationPayload.parse(JSON.parse(raw));
  } catch {
    throw new Error("INVALID_NOTIFICATION_PAYLOAD");
  }
}
