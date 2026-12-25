export function writePrivateReport(path: string, text: string): void;
export function reportFailureCategory(error: unknown): string;
export function reportResponseFailureCode(
  code: unknown,
  status: number,
): string;
