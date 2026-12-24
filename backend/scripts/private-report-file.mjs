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

function reportDestination(path) {
  const requested = resolve(path);
  mkdirSync(dirname(requested), { recursive: true });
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

export function writePrivateReport(path, text) {
  const destination = reportDestination(path);
  const temporary = join(
    dirname(destination),
    `.shopmate-report-${randomUUID()}.partial`,
  );
  const fd = openSync(temporary, "wx", 0o600);
  let replaced = false;
  try {
    try {
      writeFileSync(fd, text, "utf8");
    } finally {
      closeSync(fd);
    }
    renameSync(temporary, destination);
    replaced = true;
  } finally {
    if (!replaced) rmSync(temporary, { force: true });
  }
}
