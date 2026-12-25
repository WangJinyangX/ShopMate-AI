import type { PrivateReportKind } from "./private-report-schema.mjs";
export function writePrivateReport(
  path: string,
  text: string,
  kind: PrivateReportKind,
): void;
export function reportFailureCategory(error: unknown): string;
export function reportResponseFailureCode(
  code: unknown,
  status: number,
): string;
