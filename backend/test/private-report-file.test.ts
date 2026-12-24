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
import { writePrivateReport } from "../scripts/private-report-file.mjs";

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
  it("creates a chosen nested path with unchanged UTF-8 JSON bytes and private POSIX permissions", () => {
    const root = fixture();
    const file = join(root, "operator-selected", "custom-name.json");
    const text = JSON.stringify(
      { question: "测试", answer: "答复", n: 3 },
      null,
      2,
    );
    writePrivateReport(file, text);
    expect(readFileSync(file)).toEqual(Buffer.from(text));
    expect(readdirSync(join(root, "operator-selected"))).toEqual([
      "custom-name.json",
    ]);
    if (process.platform !== "win32")
      expect(statSync(file).mode & 0o777).toBe(0o600);
  });

  it("atomically replaces a repeated report and tightens old POSIX permissions", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, "old complete", { mode: 0o644 });
    writePrivateReport(file, "new complete");
    expect(readFileSync(file, "utf8")).toBe("new complete");
    expect(readdirSync(root)).toEqual(["report.json"]);
    if (process.platform !== "win32")
      expect(statSync(file).mode & 0o777).toBe(0o600);
  });

  it("preserves the old report and cleans only its own temp on replacement failure", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, "old complete");
    writeFileSync(join(root, "keep.partial"), "unrelated");
    faults.failRename = true;
    expect(() => writePrivateReport(file, "new complete")).toThrow(
      "synthetic report rename failure",
    );
    expect(readFileSync(file, "utf8")).toBe("old complete");
    expect(readFileSync(join(root, "keep.partial"), "utf8")).toBe("unrelated");
    expect(readdirSync(root).sort()).toEqual(["keep.partial", "report.json"]);
  });

  it("keeps the existing report intact if writing the new content fails", () => {
    const root = fixture();
    const file = join(root, "report.json");
    writeFileSync(file, "old complete");
    faults.failWrite = true;
    expect(() => writePrivateReport(file, "new complete")).toThrow(
      "synthetic report write failure",
    );
    expect(readFileSync(file, "utf8")).toBe("old complete");
    expect(readdirSync(root)).toEqual(["report.json"]);
  });

  it("rejects a directory report target without altering it", () => {
    const root = fixture();
    const target = join(root, "existing-directory");
    mkdirSync(target);
    writeFileSync(join(target, "keep.txt"), "unchanged");
    expect(() => writePrivateReport(target, "report")).toThrow(
      "Report path must be a regular file",
    );
    expect(readFileSync(join(target, "keep.txt"), "utf8")).toBe("unchanged");
    expect(readdirSync(root)).toEqual(["existing-directory"]);
  });

  it("preserves an operator-selected symlink to a regular report file", (ctx) => {
    const root = fixture();
    const target = join(root, "actual.json");
    const link = join(root, "selected.json");
    writeFileSync(target, "old complete");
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
    writePrivateReport(link, "new complete");
    expect(lstatSync(link).isSymbolicLink()).toBe(true);
    expect(readFileSync(target, "utf8")).toBe("new complete");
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
    expect(() => writePrivateReport(link, "report")).toThrow(
      "Report symlink must resolve to an existing regular file",
    );
    expect(lstatSync(link).isSymbolicLink()).toBe(true);
    expect(readdirSync(root)).toEqual(["selected.json"]);
  });
});
