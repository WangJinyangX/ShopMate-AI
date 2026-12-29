import { afterEach, describe, expect, it, vi } from "vitest";
import {
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  reportFailureCategory,
  reportResponseFailureCode,
  writePrivateReport as writeTypedReport,
} from "../scripts/private-report-file.mjs";

const faults = vi.hoisted(() => ({ failRename: false, failWrite: false }));
vi.mock("node:fs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("node:fs")>();
  return {
    ...actual,
    writeFileSync: (...args: Parameters<typeof actual.writeFileSync>) => {
      if (faults.failWrite && typeof args[0] === "number") {
        actual.writeFileSync(args[0], "incomplete");
        throw new Error("synthetic report write failure");
      }
      return actual.writeFileSync(...args);
    },
    renameSync: (...args: Parameters<typeof actual.renameSync>) => {
      if (faults.failRename) throw new Error("synthetic report rename failure");
      return actual.renameSync(...args);
    },
  };
});

const roots: string[] = [];
function reviewReport(question: string, answer: string) {
  return {
    status: "pending_human_review",
    sourceReport: "synthetic-quality.json",
    providerKind: "synthetic",
    suite: "contract",
    rubric: {
      factuality: "facts",
      relevance: "relevance",
      actionability: "actionability",
    },
    cases: [
      {
        id: "synthetic-1",
        question,
        answer,
        automatedResult: true,
        scores: { factuality: null, relevance: null, actionability: null },
        reviewer: null,
        notes: "",
      },
    ],
  };
}
const oldReport = JSON.stringify(reviewReport("Question", "old complete"));
const newReport = JSON.stringify(reviewReport("Question", "new complete"));
const writePrivateReport = (path: string, text: string) =>
  writeTypedReport(path, text, "human-review-v1");
function fixture() {
  const root = mkdtempSync(join(tmpdir(), "shopmate-test-private-report-"));
  roots.push(root);
  return root;
}
afterEach(() => {
  faults.failRename = false;
  faults.failWrite = false;
  for (const root of roots.splice(0)) rmSync(root, { recursive: true });
});

describe("private local acceptance report output", () => {
  it("rejects incomplete or non-object JSON before creating directories", () => {
    const root = fixture();
    const nested = join(root, "not-created", "report.json");
    for (const text of ["", "{", "null", "[]", "0", '"text"']) {
      expect(() => writePrivateReport(nested, text)).toThrow(
        "REPORT_JSON_INVALID",
      );
    }
    expect(readdirSync(root)).toEqual([]);
  });

  it("rejects invalid path, oversized reports and invalid UTF-8 roundtrips", () => {
    const root = fixture();
    const nested = join(root, "not-created", "report.json");
    expect(() => writePrivateReport(" ", newReport)).toThrow(
      "REPORT_PATH_INVALID",
    );
    expect(() => writePrivateReport(nested + "\0", newReport)).toThrow(
      "REPORT_PATH_INVALID",
    );
    expect(() =>
      writePrivateReport(
        nested,
        JSON.stringify({ text: "x".repeat(16 * 1024 * 1024) }),
      ),
    ).toThrow("REPORT_TOO_LARGE");
    expect(() => writePrivateReport(nested, '{"text":"\ud800"}')).toThrow(
      "REPORT_ENCODING_INVALID",
    );
    expect(readdirSync(root)).toEqual([]);
  });

  it("keeps existing bytes on invalid new reports and preserves escaped JSON text", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writePrivateReport(file, oldReport);
    expect(() => writePrivateReport(file, "{")).toThrow("REPORT_JSON_INVALID");
    expect(readFileSync(file, "utf8")).toBe(oldReport);
    const text = JSON.stringify(reviewReport("Question", "\ud800"));
    writePrivateReport(file, text);
    expect(readFileSync(file, "utf8")).toBe(text);
  });

  it("rejects ambiguous evidence before creating or replacing a report", () => {
    const root = fixture();
    const existing = join(root, "existing.json");
    writePrivateReport(existing, oldReport);
    const duplicate = newReport.replace(
      '"answer":',
      '"answer":"earlier answer","answer":',
    );
    expect(JSON.parse(duplicate)).toEqual(JSON.parse(newReport));
    for (const file of [existing, join(root, "new", "report.json")]) {
      expect(() => writePrivateReport(file, duplicate)).toThrow(
        "REPORT_JSON_INVALID",
      );
    }
    expect(readFileSync(existing, "utf8")).toBe(oldReport);
    expect(readdirSync(root)).toEqual(["existing.json"]);
  });

  it("accepts exactly 16 MiB of UTF-8 evidence and rejects one byte more", () => {
    const file = join(fixture(), "report.json");
    const review = reviewReport("原文", "证据");
    const sample = review.cases[0];
    review.cases = Array.from({ length: 16 }, (_, i) => ({
      ...sample,
      id: "case-" + i,
      notes: i === 0 ? "" : "x".repeat(1024 * 1024),
    }));
    const limit = 16 * 1024 * 1024;
    review.cases[0].notes = "x".repeat(
      limit - Buffer.byteLength(JSON.stringify(review)),
    );
    const exact = JSON.stringify(review);
    expect(Buffer.byteLength(exact)).toBe(limit);
    writePrivateReport(file, exact);
    review.cases[0].notes += "x";
    expect(() => writePrivateReport(file, JSON.stringify(review))).toThrow(
      "REPORT_TOO_LARGE",
    );
    expect(readFileSync(file, "utf8")).toBe(exact);
  });

  it("only reports a fixed failure category without arbitrary exception text", () => {
    expect(reportFailureCategory(new Error("HTTP_503"))).toBe("HTTP_503");
    expect(reportFailureCategory(new Error("QUALITY_RUN_TIMEOUT"))).toBe(
      "QUALITY_RUN_TIMEOUT",
    );
    expect(reportFailureCategory(new Error("unexpected local detail"))).toBe(
      "REPORT_OPERATION_FAILED",
    );
    expect(reportFailureCategory("unexpected detail")).toBe(
      "REPORT_OPERATION_FAILED",
    );
    const timedOut = new Error("unrecorded detail");
    timedOut.name = "TimeoutError";
    expect(reportFailureCategory(timedOut)).toBe("REQUEST_TIMEOUT");
  });

  it("retains only fixed structured response codes or the actual HTTP status", () => {
    expect(reportResponseFailureCode("DATABASE_BUSY", 503)).toBe(
      "DATABASE_BUSY",
    );
    expect(reportResponseFailureCode("INVALID_JSON_RESPONSE", 502)).toBe(
      "INVALID_JSON_RESPONSE",
    );
    expect(reportResponseFailureCode("HTTP_403", 403)).toBe("HTTP_403");
    expect(reportResponseFailureCode("HTTP_403", 500)).toBe("HTTP_ERROR");
    expect(reportResponseFailureCode("unexpected detail", 500)).toBe(
      "HTTP_ERROR",
    );
    expect(reportResponseFailureCode({ detail: "ignored" }, 500)).toBe(
      "HTTP_ERROR",
    );
    expect(reportResponseFailureCode(undefined, 400)).toBe("HTTP_ERROR");
  });

  it("creates a chosen nested path with unchanged UTF-8 JSON bytes and private POSIX permissions", () => {
    const root = fixture();
    const file = join(root, "operator-selected", "custom-name.json");
    const text = JSON.stringify(reviewReport("测试", "答复"), null, 2);
    writePrivateReport(file, text);
    expect(readFileSync(file)).toEqual(Buffer.from(text));
    expect(readdirSync(join(root, "operator-selected"))).toEqual([
      "custom-name.json",
    ]);
    if (process.platform !== "win32") {
      expect(statSync(file).mode & 0o777).toBe(0o600);
      expect(statSync(join(root, "operator-selected")).mode & 0o777).toBe(
        0o700,
      );
    }
  });

  it("atomically replaces a repeated report and tightens old POSIX permissions", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, oldReport, { mode: 0o644 });
    writePrivateReport(file, newReport);
    expect(readFileSync(file, "utf8")).toBe(newReport);
    expect(readdirSync(root)).toEqual(["report.json"]);
    if (process.platform !== "win32")
      expect(statSync(file).mode & 0o777).toBe(0o600);
  });

  it("preserves the old report and cleans only its own temp on replacement failure", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, oldReport);
    writeFileSync(join(root, "keep.partial"), "unrelated");
    faults.failRename = true;
    expect(() => writePrivateReport(file, newReport)).toThrow(
      "synthetic report rename failure",
    );
    expect(readFileSync(file, "utf8")).toBe(oldReport);
    expect(readFileSync(join(root, "keep.partial"), "utf8")).toBe("unrelated");
    expect(readdirSync(root).sort()).toEqual(["keep.partial", "report.json"]);
  });

  it("keeps the existing report intact if writing the new content fails", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, oldReport);
    faults.failWrite = true;
    expect(() => writePrivateReport(file, newReport)).toThrow(
      "synthetic report write failure",
    );
    expect(readFileSync(file, "utf8")).toBe(oldReport);
    expect(readdirSync(root)).toEqual(["report.json"]);
  });

  it("rejects a directory report target without altering it", () => {
    const root = fixture();
    const target = join(root, "existing-directory");
    mkdirSync(target);
    writeFileSync(join(target, "keep.txt"), "unchanged");
    expect(() => writePrivateReport(target, newReport)).toThrow(
      "Report path must be a regular file",
    );
    expect(readFileSync(join(target, "keep.txt"), "utf8")).toBe("unchanged");
    expect(readdirSync(root)).toEqual(["existing-directory"]);
  });

  it("preserves an operator-selected symlink to a regular report file", (ctx) => {
    const root = fixture();
    const target = join(root, "actual.json");
    const link = join(root, "selected.json");
    writeFileSync(target, oldReport);
    try {
      symlinkSync(target, link, "file");
    } catch (error) {
      if (
        process.platform === "win32" &&
        (error as NodeJS.ErrnoException).code === "EPERM"
      ) {
        ctx.skip(
          "Windows file symlink creation permission unavailable; Linux must run this test",
        );
        return;
      }
      throw error;
    }
    writePrivateReport(link, newReport);
    expect(lstatSync(link).isSymbolicLink()).toBe(true);
    expect(readFileSync(target, "utf8")).toBe(newReport);
    expect(readdirSync(root).sort()).toEqual(["actual.json", "selected.json"]);
  });

  it("explicitly refuses a dangling symlink rather than changing its destination", (ctx) => {
    const root = fixture();
    const link = join(root, "selected.json");
    try {
      symlinkSync(join(root, "missing.json"), link, "file");
    } catch (error) {
      if (
        process.platform === "win32" &&
        (error as NodeJS.ErrnoException).code === "EPERM"
      ) {
        ctx.skip(
          "Windows file symlink creation permission unavailable; Linux must run this test",
        );
        return;
      }
      throw error;
    }
    expect(() => writePrivateReport(link, newReport)).toThrow(
      "Report symlink must resolve to an existing regular file",
    );
    expect(lstatSync(link).isSymbolicLink()).toBe(true);
    expect(readdirSync(root)).toEqual(["selected.json"]);
  });
});
