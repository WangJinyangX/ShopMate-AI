export type PrivateReportKind =
  "quality-v2" | "human-review-v1" | "fault-v1" | "stability-v1";
export function validateReportDocument(
  kind: PrivateReportKind,
  value: unknown,
): Record<string, unknown>;
export function validateLoadDiagnostics(value: unknown): void;
export function validateQualityBudget(value: unknown): void;
export function validateQualityCase(value: unknown): void;
export function reportRunFailureCode(value: unknown): string | null | undefined;
