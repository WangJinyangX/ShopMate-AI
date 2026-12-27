import { spawnSync } from "node:child_process";
import { mkdtempDisposableSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";

// Exercise the actual CLI without sending requests to a local store.
function runLoad(seconds: string, status: number) {
  using dir = mkdtempDisposableSync(join(tmpdir(), "shopmate-load-cli-"));
  const result = spawnSync(
    process.execPath,
    [
      "--import",
      "tsx",
      "--input-type=module",
      "--eval",
      `globalThis.fetch = async (url) => {
       if (url.endsWith("/login"))
         return new Response(null, {headers: {"set-cookie": "session=test; Path=/"}});
       await new Promise(resolve => setTimeout(resolve, 10));
       return new Response(null, {status: ${status}});
     };
     await import("./scripts/load/load.ts");`,
    ],
    {
      encoding: "utf8",
      env: {
        ...process.env,
        LOAD_SECONDS: seconds,
        LOAD_TEST_ALLOWED: "1",
        LOAD_CONTAINER: "",
        LOAD_OBSERVE_BACKUPS: "0",
        LOAD_REPORT: join(dir.path, "result.json"),
        LOAD_BASE_URL: "http://127.0.0.1:18088",
      },
    },
  );
  if (result.error) throw result.error;
  return result;
}

it("rejects invalid load duration instead of passing a zero-request run", () => {
  const run = runLoad("abc", 200);
  expect(run.status).toBe(1);
  expect(run.stderr).toContain("Invalid duration");
});

it.each([
  [200, 0],
  [429, 1],
])(
  "requires served requests at the one-second lower bound (HTTP %i)",
  (status, exit) => {
    const run = runLoad("1", status);
    expect(run.status, run.stderr).toBe(exit);
    const report = JSON.parse(run.stdout);
    expect(report.requests).toBeGreaterThan(0);
    expect(report.statusCounts[status]).toBe(report.requests);
  },
);
