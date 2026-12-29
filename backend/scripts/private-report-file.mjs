/** Replace an operator-selected local JSON report only after private, complete creation. */
import { randomUUID } from "node:crypto";
import {
  closeSync,
  lstatSync,
  mkdirSync,
  openSync,
  realpathSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { validateReportDocument } from "./private-report-schema.mjs";

function reportDestination(path) {
  const requested = resolve(path);
  // New directories inherit the operator-selected local destination and use
  // owner-only POSIX permissions. Existing directories/Windows ACLs are not changed.
  mkdirSync(dirname(requested), { recursive: true, mode: 0o700 });
  let entry;
  try {
    entry = lstatSync(requested);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return join(realpathSync(dirname(requested)), basename(requested));
  }
  // Preserve the operator's existing symlink destination rather than replacing the link.
  if (entry.isSymbolicLink()) {
    let target;
    try {
      target = realpathSync(requested);
    } catch {
      throw new Error(
        "Report symlink must resolve to an existing regular file",
      );
    }
    if (!statSync(target).isFile())
      throw new Error(
        "Report symlink must resolve to an existing regular file",
      );
    return target;
  }
  if (!entry.isFile()) throw new Error("Report path must be a regular file");
  return join(realpathSync(dirname(requested)), basename(requested));
}

const maximumReportBytes = 16 * 1024 * 1024;

function serializeReport(path, text, kind) {
  if (typeof path !== "string" || !path.trim() || path.includes("\0"))
    throw new Error("REPORT_PATH_INVALID");
  if (typeof text !== "string") throw new Error("REPORT_JSON_INVALID");
  if (Buffer.byteLength(text, "utf8") > maximumReportBytes)
    throw new Error("REPORT_TOO_LARGE");
  if (Buffer.from(text, "utf8").toString("utf8") !== text)
    throw new Error("REPORT_ENCODING_INVALID");
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error("REPORT_JSON_INVALID");
  }
  if (value === null || typeof value !== "object" || Array.isArray(value))
    throw new Error("REPORT_JSON_INVALID");
  const report = validateReportDocument(kind, value);
  // Match the two writer formats exactly. Parsing alone discards duplicate
  // members, so never persist evidence that cannot be reproduced losslessly.
  const serialized = JSON.stringify(
    report,
    null,
    text.startsWith("{\n") ? 2 : 0,
  );
  if (serialized !== text) throw new Error("REPORT_JSON_INVALID");
  return serialized;
}

const knownFailureCodes = new Set([
  "PROXY_STATUS_FAILED",
  "ACCEPTANCE_BUDGET_TOO_LARGE",
  "ACCEPTANCE_TIME_EXHAUSTED",
  "ACCEPTANCE_BUDGET_EXHAUSTED",
  "QUALITY_RUN_TIMEOUT",
  "EXISTING_QUALITY_DOCUMENT_CHANGED",
  "DOCUMENT_INDEX_OR_EXTRACTION_FAILED",
  "RAG_PROBES_INCOMPLETE",
  "EXPECTED_TWO_FULFILLMENT_ALLOCATIONS",
  "AFTER_SALE_CLARIFICATION_INCORRECT",
  "FOLLOWUP_PRECONDITION_FAILED",
  "FAULT_API_RECOVERY_TIMEOUT",
  "FAULT_HOLDER_EXITED",
  "FAULT_LOST_RESPONSE_FAILED",
  "REPORT_PATH_INVALID",
  "REPORT_JSON_INVALID",
  "REPORT_TOO_LARGE",
  "REPORT_ENCODING_INVALID",
  "REPORT_SCHEMA_INVALID",
]);

// Preserve fixed local failure categories without copying remote bodies or exception text.
export function reportFailureCategory(error) {
  if (!(error instanceof Error)) return "REPORT_OPERATION_FAILED";
  if (knownFailureCodes.has(error.message)) return error.message;
  if (/^HTTP_[45][0-9]{2}$/.test(error.message)) return error.message;
  if (error.name === "TimeoutError") return "REQUEST_TIMEOUT";
  if (error.name === "AbortError") return "REQUEST_ABORTED";
  if (error.name === "AssertionError") return "ASSERTION_FAILED";
  return "REPORT_OPERATION_FAILED";
}

const knownResponseCodes = new Set([
  "HTTP_ERROR",
  "INVALID_JSON_RESPONSE",
  "INVALID_INPUT",
  "UNSUPPORTED_CONTENT_ENCODING",
  "DATABASE_BUSY",
  "INTERNAL_ERROR",
  "IDEMPOTENCY_CONFLICT",
  "REQUEST_ID_REQUIRED",
  "VERSION_REQUIRED",
  "LEGACY_STATE_DISABLED",
  "AI_PROVIDER_BUDGET_CONTEXT_REQUIRED",
  "AI_PROVIDER_BUDGET_EXHAUSTED",
  "AI_PROVIDER_BUDGET_UNAVAILABLE",
  "AI_USER_BUDGET_EXHAUSTED",
  "PROVIDER_CANCELLED",
]);

// A response code is diagnostic metadata, not arbitrary response content.
export function reportResponseFailureCode(code, status) {
  if (typeof code !== "string") return "HTTP_ERROR";
  if (knownResponseCodes.has(code)) return code;
  if (
    Number.isInteger(status) &&
    status >= 400 &&
    status <= 599 &&
    code === `HTTP_${status}`
  )
    return code;
  return "HTTP_ERROR";
}

export function writePrivateReport(path, text, kind) {
  const serialized = serializeReport(path, text, kind);
  const destination = reportDestination(path);
  const temporary = join(
    dirname(destination),
    `.shopmate-report-${randomUUID()}.partial`,
  );
  const fd = openSync(temporary, "wx", 0o600);
  let replaced = false;
  try {
    try {
      writeFileSync(fd, serialized, "utf8");
    } finally {
      closeSync(fd);
    }
    renameSync(temporary, destination);
    replaced = true;
  } finally {
    if (!replaced) rmSync(temporary, { force: true });
  }
}
