export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
  }
}

export function requireThat(
  condition: unknown,
  message: string,
): asserts condition {
  if (!condition) throw new HttpError(400, message);
}
