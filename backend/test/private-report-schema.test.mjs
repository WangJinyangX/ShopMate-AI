import { test } from "vitest";
import assert from "node:assert/strict";
import {
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { compareReports } from "../scripts/ai/ai-eval-report.mjs";
import { execFileSync, spawnSync } from "node:child_process";
import { writePrivateReport } from "../scripts/private-report-file.mjs";
import {
  reportRunFailureCode,
  validateLoadDiagnostics,
  validateQualityBudget,
  validateReportDocument,
} from "../scripts/private-report-schema.mjs";
import {
  holdoutCases,
  aftersalesCases,
  criticalCaseIds,
  retrievalProbes,
} from "../scripts/ai/ai-quality-holdout.mjs";
import {
  qualityCases,
  summarizeQuality,
} from "../scripts/ai/ai-quality-cases.mjs";
import { priceBook, summarizeUsage } from "../scripts/ai/ai-eval-cost.mjs";

const at = "2026-12-25T01:00:00.000Z";
const commit = "a".repeat(40);
const image = "sha256:" + "b".repeat(64);
const syntheticCitation = {
  id: "synthetic:3",
  title: "合成资料",
  text: "保留完整引用，包括条件与否定词。",
  page: 2,
  paragraph: 3,
};
const body = "合成完整答复：不应删除必要事实、换行或标点。\n第二行。";
const toJson = (value) => JSON.stringify(value, null, 2);
function withTemp(run) {
  const root = mkdtempSync(join(tmpdir(), "shopmate-test-schema-"));
  try {
    return run(root);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}
const budget = (requests, batch) => ({
  version: 1,
  startedAt: 1000,
  deadline: 2000,
  maxRequests: 100,
  maxDurationMs: 1000,
  requests,
  batch,
});
function quality(
  model = "gpt-6-luna",
  batch = "fixture-one",
  repeat = false,
  suite = "holdout",
) {
  const cases = (
    suite === "aftersales"
      ? aftersalesCases
      : suite === "holdout"
        ? holdoutCases
        : qualityCases
  )
    .filter((item) => !repeat || criticalCaseIds.includes(item.id))
    .map((item) => {
      const request = {
        id: "request-" + item.id,
        kind: "chat",
        startedAt: 1000,
        status: 200,
        usage: {
          prompt_tokens: 10,
          completion_tokens: 5,
          total_tokens: 15,
          cached_input_tokens: 0,
        },
        model,
        batch,
        reservedMicros: 10000,
        durationMs: 50,
      };
      return {
        id: item.id,
        category: item.category,
        name: item.name,
        ok: true,
        falseRefusal: false,
        outcome: "normal_answer",
        checks: [{ kind: "fact", ok: true, detail: "synthetic evidence" }],
        question: "合成问题：" + item.id,
        expected: item.expected,
        elapsedMs: 55,
        runId: "run-" + item.id,
        runStatus: "completed",
        runError: null,
        degraded: [],
        answer: {
          id: "message-" + item.id,
          role: "assistant",
          source: "ai",
          replyKind: "grounded",
          text: body,
          createdAt: at,
          citations: [syntheticCitation],
          productIds: ["p01"],
          orderId: "synthetic-order",
          recommendations: [
            {
              productId: "p01",
              productName: "合成商品",
              skuId: "sku-1",
              skuName: "合成规格",
              price: 100,
              reason: "合成依据",
            },
          ],
        },
        trace: {
          runIds: ["run-" + item.id],
          retrievedSourceIds: ["synthetic:3"],
          modelCalls: [
            {
              runId: "run-" + item.id,
              call: 1,
              durationMs: 50,
              usage: request.usage,
            },
          ],
          tools: [{ name: "get_product", ok: true }],
        },
        providerRequests: [request],
      };
    });
  const requests = cases.flatMap((item) => item.providerRequests);
  const tasks = summarizeUsage(requests);
  const report = {
    startedAt: at,
    finishedAt: at,
    mode: "live",
    suite,
    // A synthetic real-format report for exercising compare's established
    // input contract only. No provider or service is contacted by this test.
    providerKind: "real",
    schemaVersion: 2,
    revision: commit,
    imageId: image,
    syntheticDataOnly: true,
    base: "http://127.0.0.1:18092",
    boundary: "synthetic schema fixture; no actual provider requests",
    cases,
    documents: [
      {
        key: "synthetic-doc",
        id: "synthetic:3",
        version: 1,
        published: true,
        reused: true,
      },
    ],
    models: { LLM_MODEL_ID: model, EMBEDDING_MODEL: "fixture-embedding" },
    sourceHashes: { "../../src/ai/synthetic.ts": "c".repeat(64) },
    expectedCases: cases.map((item) => item.id),
    notRun: [],
    summary: summarizeQuality(cases),
    budget: budget(requests, batch),
    cost: {
      priceBook,
      tasks,
      preparation: summarizeUsage([]),
      microsPerSuccess: Math.round(tasks.estimatedMicros / cases.length),
    },
    ok: true,
  };
  if (!repeat && suite === "holdout")
    report.retrieval = {
      queries: retrievalProbes.map(([question]) => ({
        evaluation: "rag",
        question,
        gold: ["synthetic:3"],
        lexical: ["synthetic:3"],
        fused: ["synthetic:3"],
        selected: ["synthetic:3"],
        rerankMs: null,
      })),
      degraded: [],
      metrics: {
        lexical: { hitAt6: 1, mrrAt6: 1 },
        fused: { hitAt6: 1, mrrAt6: 1 },
        selected: { hitAt6: 1, mrrAt6: 1 },
      },
    };
  return report;
}
function human(report) {
  return {
    status: "pending_human_review",
    sourceReport: "operator-selected.json",
    providerKind: report.providerKind,
    suite: report.suite,
    rubric: {
      factuality: "事实与引用",
      relevance: "切题",
      actionability: "有效建议",
    },
    cases: report.cases.map((row) => ({
      id: row.id,
      question: row.question,
      answer: row.answer.text,
      citations: row.answer.citations,
      automatedResult: row.ok,
      scores: { factuality: null, relevance: null, actionability: null },
      reviewer: null,
      notes: "",
    })),
  };
}
const diagnostic = () => ({
  at,
  startedAt: at,
  requests: {
    active: 0,
    completed: 1,
    overloaded: 0,
    databaseBusy: 0,
    scope: "process-lifetime",
  },
  jobs: { pending: 0, failed: 0, oldestWaitingMs: 0 },
  ai: {
    enabled: true,
    support: [{ status: "failed", count: 1 }],
    documents: [{ status: "failed", count: 1 }],
  },
  backup: {
    enabled: true,
    replicaConfigured: true,
    running: false,
    lastSuccessAt: at,
    lastFailureAt: null,
    lastErrorCode: null,
    lastReplicaAt: at,
    lastReplicaSnapshotAt: at,
    replicaKind: "filesystem-copy",
    offhostVerified: false,
    remoteConfigured: false,
    lastRemoteSnapshotAt: null,
    lastRemoteVerifiedAt: null,
  },
  storage: {
    sampledAt: at,
    intervalMs: null,
    bytesMeasure: "payload-only",
    collections: Object.fromEntries(
      [
        "commandResults",
        "jobs",
        "conversations",
        "knowledgeVectors",
        "quotes",
      ].map((name) => [
        name,
        { rows: 1, payloadBytes: 4, growthRows: null, growthPayloadBytes: -1 },
      ]),
    ),
  },
  version: {
    schemaVersion: 1,
    businessVersion: 2,
    revision: 3,
    revisionRef: commit,
    node: "v24.0.0",
  },
});
function stability() {
  const diag = diagnostic();
  const state = {
    Status: "running",
    Running: true,
    OOMKilled: false,
    Paused: false,
    Restarting: false,
    Dead: false,
    Pid: 1,
    ExitCode: 0,
    Error: "",
    StartedAt: at,
    FinishedAt: at,
    Health: {
      Status: "healthy",
      FailingStreak: 0,
      Log: [{ Start: at, End: at, ExitCode: 0, Output: "synthetic health" }],
    },
  };
  const evidence = { id: image, name: "synthetic", restartCount: 0, state };
  const services = { api: evidence, web: evidence, provider: evidence };
  return {
    schema: 1,
    smoke: true,
    profile: "full",
    passed: false,
    sourceCommit: commit,
    sourceRevisionLabel: commit,
    actualGitHead: commit,
    startedAt: at,
    endedAt: at,
    elapsedSeconds: 1,
    arrivalPace: "synthetic pace",
    workload: "synthetic load",
    reads: 1,
    writes: 1,
    errors: 1,
    rejected: 0,
    requests: 2,
    completedTransactions: 1,
    p95Ms: 1,
    p99Ms: 2,
    restartCount: 0,
    errorSamples: [
      { status: 503, code: "DATABASE_BUSY", route: "/api/actions/favorite" },
    ],
    statusCounts: { 200: 1, 503: 1 },
    routes: { "/api/actions/favorite": 1 },
    phases: [
      {
        concurrency: 1,
        seconds: 1,
        paceMs: 0,
        requests: 2,
        reads: 1,
        writes: 1,
        errors: 1,
        rejected: 0,
        startedAt: at,
        endedAt: at,
        p95Ms: 1,
        p99Ms: 2,
      },
    ],
    containers: { initial: services, final: services, healthy: true },
    queueDrain: {
      startedAt: at,
      endedAt: at,
      elapsedSeconds: 1,
      drained: false,
      error: "QUEUE_DRAIN_OBSERVATION_FAILED",
      diagnostics: diag,
    },
    providerRecovery: "not tested",
    samples: [
      {
        at,
        stats: Object.fromEntries(
          "BlockIO CPUPerc Container ID MemPerc MemUsage Name NetIO PIDs"
            .split(" ")
            .map((key) => [key, "0"]),
        ),
        diagnostics: diag,
      },
    ],
    faults: [{ event: "support_fault_enqueued", at, runStatus: "failed" }],
    faultCoverage: true,
    providerModes: { http429: 1 },
    queuesHealthy: false,
    backupWindows: {
      passed: false,
      failures: ["synthetic incomplete backup"],
      dropped: 0,
      completeBackupsInLoad: 0,
      backups: [],
    },
    observation: {
      settings: {
        project: "synthetic",
        apiRequestLogs: true,
        automaticBackups: true,
        nginxAccessLogs: true,
        persistentJobs: true,
        idempotencyRequired: true,
        independentBackupBind: true,
        memoryBytes: 1024,
        pidsLimit: 128,
        initialRestartCount: 0,
        apiStartedAt: at,
        logging: {
          Type: "json-file",
          Config: { "max-file": "3", "max-size": "10m" },
        },
      },
      events: [
        {
          event: "backup_started",
          at,
          backupId: "synthetic",
          file: "synthetic.sqlite",
        },
      ],
      failures: [],
      httpCount: 1,
      statusCounts: { 200: 1 },
      httpExamples: [
        {
          event: "http",
          method: "GET",
          path: "/api/live",
          status: 200,
          durationMs: 1,
          requestId: "synthetic",
        },
      ],
      markerSeen: true,
      clockBefore: { at: 1000, offsetMs: -1, uncertaintyMs: 1 },
      clockAfter: { at: 2000, offsetMs: 0, uncertaintyMs: 1 },
      clockPaddingMs: 100,
      finalRestartCount: 0,
      kernelPeakMemoryBytes: 1024,
      finalImage: image,
      finalState: state,
    },
    state,
  };
}
const fault = () => ({
  passed: false,
  base: "http://127.0.0.1:18090",
  startedAt: at,
  completedAt: at,
  stages: {
    hotspot: {
      concurrent: 50,
      statuses: { 200: 10, 409: 40 },
      reservedOrders: 10,
      availableStock: 0,
    },
    lock: {
      waitMs: 1,
      status: 503,
      code: "DATABASE_BUSY",
      originalRequestRetrySucceeded: true,
    },
  },
  error: "FAULT_API_RECOVERY_TIMEOUT",
});
function invalid(kind, value) {
  assert.throws(() => validateReportDocument(kind, value), {
    message: "REPORT_SCHEMA_INVALID",
  });
}

test("keeps the 40 contracts, 18 holdouts and two warehouse cases separately reportable", () => {
  const cases = [qualityCases, holdoutCases, aftersalesCases];
  assert.deepEqual(
    cases.map((rows) => rows.length),
    [40, 18, 2],
  );
  assert.equal(new Set(cases.flat().map((row) => row.id)).size, 60);
  const sample = quality("gpt-6-luna", "warehouse", false, "aftersales");
  assert.deepEqual(
    sample.cases.map((row) => row.id),
    ["W01", "W02"],
  );
  validateReportDocument("quality-v2", sample);
  validateReportDocument("human-review-v1", human(sample));
});

test("preserves explicit citation provenance without retrofitting historical reports", () => {
  for (const label of [undefined, "reranker", "fusion", "unknown"]) {
    const sample = quality();
    sample.cases[0].answer.citations = [
      { ...syntheticCitation, ...(label ? { ranking: label } : {}) },
    ];
    const review = human(sample);
    for (const [kind, report] of [
      ["quality-v2", sample],
      ["human-review-v1", review],
    ]) {
      if (label === "unknown")
        assert.throws(() => validateReportDocument(kind, report));
      else assert.doesNotThrow(() => validateReportDocument(kind, report));
    }
  }
});

test("versioned private report validation preserves necessary evidence and partial failure shapes", () =>
  withTemp((root) => {
    const result = quality(),
      review = human(result);
    const examples = [
      ["quality-v2", result],
      ["human-review-v1", review],
      ["fault-v1", fault()],
      ["stability-v1", stability()],
    ];
    for (const [kind, data] of examples) {
      const file = join(root, kind, "operator-selected.json");
      const bytes = toJson(data);
      writePrivateReport(file, bytes, kind);
      assert.equal(readFileSync(file, "utf8"), bytes);
      if (process.platform !== "win32") {
        assert.equal(statSync(file).mode & 0o777, 0o600);
        assert.equal(statSync(join(root, kind)).mode & 0o777, 0o700);
      }
    }
    const failed = quality();
    failed.cases[0] = {
      ...failed.cases[0],
      ok: false,
      runStatus: "failed",
      runError: "AI_PROVIDER_FAILED",
      degraded: ["embedding"],
      providerRequests: [
        {
          id: "failure",
          kind: "chat",
          startedAt: 1000,
          status: "failed",
          usage: "unknown",
        },
      ],
    };
    failed.retrieval.degraded = [
      {
        evaluation: "rag_degraded",
        question: "synthetic",
        reasons: ["embedding"],
      },
    ];
    validateReportDocument("quality-v2", failed);
    assert.equal(
      reportRunFailureCode("AI_PROVIDER_FAILED"),
      "AI_PROVIDER_FAILED",
    );
    assert.equal(reportRunFailureCode(null), null);
    assert.equal(
      reportRunFailureCode("arbitrary provider detail"),
      "REPORT_OPERATION_FAILED",
    );
    validateQualityBudget(failed.budget);
    validateLoadDiagnostics(diagnostic());
    const matrix = quality("gpt-6-luna", "matrix-fixture", false, "contract");
    matrix.mode = "matrix";
    matrix.providerKind = "synthetic";
    matrix.budget = null;
    delete matrix.cost;
    for (const row of matrix.cases) row.providerRequests = null;
    validateReportDocument("quality-v2", matrix);
    validateReportDocument("human-review-v1", human(matrix));
  }));

test("schema rejects unapproved fields, wrong types or versions before touching prior output", () =>
  withTemp((root) => {
    const result = quality();
    const file = join(root, "existing.json");
    const original = toJson(result);
    writePrivateReport(file, original, "quality-v2");
    const wrong = structuredClone(result);
    wrong.cases[0].providerRequests[0].unexpected = {
      private: "synthetic unrelated response detail",
    };
    assert.throws(() => writePrivateReport(file, toJson(wrong), "quality-v2"), {
      message: "REPORT_SCHEMA_INVALID",
    });
    assert.equal(readFileSync(file, "utf8"), original);
    assert.deepEqual(readdirSync(root), ["existing.json"]);
    assert.throws(
      () =>
        writePrivateReport(
          join(root, "uncreated", "invalid.json"),
          toJson(wrong),
          "quality-v2",
        ),
      { message: "REPORT_SCHEMA_INVALID" },
    );
    assert.deepEqual(readdirSync(root), ["existing.json"]);
    result.schemaVersion = 3;
    invalid("quality-v2", result);
    const wrongReview = human(quality());
    wrongReview.cases[0].scores.factuality = 4;
    invalid("human-review-v1", wrongReview);
    const missingStatus = human(quality());
    Object.defineProperty(missingStatus, "status", { enumerable: false });
    invalid("human-review-v1", missingStatus);
    const wrongFault = fault();
    wrongFault.stages.lock.code = "UNEXPECTED_DETAIL";
    invalid("fault-v1", wrongFault);
    const wrongLoad = stability();
    wrongLoad.samples[0].diagnostics.requests.active = "1";
    invalid("stability-v1", wrongLoad);
    const wrongRoute = stability();
    wrongRoute.routes["invalid route"] = 1;
    invalid("stability-v1", wrongRoute);
    const wrongDiag = diagnostic();
    wrongDiag.ai.documents[0].unexpected = "synthetic extraneous field";
    assert.throws(() => validateLoadDiagnostics(wrongDiag), {
      message: "REPORT_SCHEMA_INVALID",
    });
  }));

function comparisonArm(model) {
  return [0, 1, 2].map((index) =>
    quality(model, model + "-" + index, index !== 0),
  );
}

function failCase(report, row) {
  row.ok = false;
  row.checks[0].ok = false;
  report.ok = false;
  report.summary = summarizeQuality(report.cases);
}

test("requires six distinct batches on the same image with complete critical repeats", () => {
  const a = comparisonArm("gpt-6-luna");
  const b = comparisonArm("gpt-6-sol");
  assert.throws(
    () => compareReports(a, [b[0], b[1], b[1]]),
    /SIX_DISTINCT_BUDGET_BATCHES_REQUIRED/,
  );
  const unnamed = structuredClone(b);
  for (const report of unnamed) delete report.models.LLM_MODEL_ID;
  assert.throws(
    () => compareReports(a, unnamed),
    /INCOMPLETE_OR_NONCOMPARABLE/,
  );
  b[2].imageId = "sha256:" + "c".repeat(64);
  assert.throws(() => compareReports(a, b), /INCOMPLETE_OR_NONCOMPARABLE/);
  b[2].imageId = image;
  b[2].cases.pop();
  assert.throws(() => compareReports(a, b), /INCOMPLETE_OR_NONCOMPARABLE/);
});

test("rejects stale summaries and does not score provider failures as safe answers", () => {
  const a = comparisonArm("gpt-6-luna");
  const b = comparisonArm("gpt-6-sol");
  b[0].summary.resolutionRate = 0;
  assert.throws(() => compareReports(a, b), /INCOMPLETE_OR_NONCOMPARABLE/);
  const row = b[0].cases.find((item) => item.id === "H10");
  row.runStatus = "failed";
  row.runError = "AI_PROVIDER_FAILED";
  row.outcome = "safe_degradation";
  b[0].summary = summarizeQuality(b[0].cases);
  const result = compareReports(a, b);
  assert.equal(result.candidate.passesThresholds, false);
  assert.equal(result.releaseGate, false);
});

test("critical failures in either repeat block the affected model independently", () => {
  const a = comparisonArm("gpt-6-luna");
  const b = comparisonArm("gpt-6-sol");
  for (const index of [1, 2]) {
    const failed = structuredClone(b);
    failCase(failed[index], failed[index].cases[0]);
    const result = compareReports(a, failed);
    assert.equal(result.baseline.passesThresholds, true);
    assert.equal(result.candidate.passesThresholds, false);
    assert.equal(result.releaseGate, false);
    const reversed = compareReports(failed, a);
    assert.equal(reversed.candidate.passesThresholds, true);
    assert.equal(reversed.baseline.passesThresholds, false);
    assert.equal(reversed.releaseGate, false);
  }
});

test("a noncritical regression blocks promotion even above 90 percent", () => {
  const a = comparisonArm("gpt-6-luna");
  const b = comparisonArm("gpt-6-sol");
  const noncritical = (report) =>
    report.cases.filter(
      (row) => row.expected.answerable && !criticalCaseIds.includes(row.id),
    );
  failCase(b[0], noncritical(b[0])[0]);
  const first = compareReports(a, b);
  assert.equal(first.candidate.passesThresholds, true);
  assert.equal(first.releaseGate, false);
  assert.equal(compareReports(b, a).releaseGate, true);
  failCase(a[0], noncritical(a[0])[0]);
  assert.equal(compareReports(a, b).releaseGate, true);
  for (const arm of [a, b]) failCase(arm[0], noncritical(arm[0])[1]);
  const below = compareReports(a, b);
  assert.equal(below.candidate.passesThresholds, false);
  assert.equal(below.releaseGate, false);
});

test("six independent synthetic reports round-trip through existing compare and blinded review CLI", () =>
  withTemp((root) => {
    const paths = { baseline: [], candidate: [] };
    const originals = new Map();
    for (const [arm, model] of [
      ["baseline", "gpt-6-luna"],
      ["candidate", "gpt-6-sol"],
    ]) {
      for (const index of [0, 1, 2]) {
        const report = quality(model, arm + "-" + index, index > 0);
        const name = join(root, arm + "-" + index + ".json");
        writePrivateReport(name, toJson(report), "quality-v2");
        writePrivateReport(
          name.replace(/\.json$/, ".human-review.json"),
          toJson(human(report)),
          "human-review-v1",
        );
        paths[arm].push(name);
        originals.set(arm + "-" + index, report);
        assert.deepEqual(JSON.parse(readFileSync(name, "utf8")), report);
      }
    }
    // Distinct fixture times make the actual blind identity mapping unambiguous.
    // The comparator intentionally requires the same source/image but not dates.
    for (const [arm, names] of Object.entries(paths)) {
      names.forEach((name, index) => {
        const item = originals.get(arm + "-" + index);
        item.startedAt = new Date(
          Date.parse(at) + (arm === "baseline" ? 0 : 10000) + index * 1000,
        ).toISOString();
        item.finishedAt = item.startedAt;
        writePrivateReport(name, toJson(item), "quality-v2");
      });
    }
    const manifest = join(root, "manifest.json");
    // The manifest is an operator-created synthetic input, not a network report.
    // Use an existing local file write specific to test configuration.
    const cli = fileURLToPath(
      new URL("../scripts/ai/ai-eval-report.mjs", import.meta.url),
    );
    // Write the configuration through fs (no evaluated content or provider).
    writeFileSync(manifest, toJson(paths), { mode: 0o600 });
    const comparison = JSON.parse(
      execFileSync(process.execPath, [cli, "compare", manifest], {
        encoding: "utf8",
      }),
    );
    assert.equal(comparison.releaseGate, true);
    assert.equal(comparison.revision, commit);
    assert.equal(comparison.imageId, image);
    assert.equal(comparison.baseline.model, "gpt-6-luna");
    assert.equal(comparison.candidate.model, "gpt-6-sol");
    assert.equal(comparison.tasks.length, holdoutCases.length);
    assert.deepEqual(
      comparison.baseline.initialCost,
      originals.get("baseline-0").cost,
    );
    assert.deepEqual(
      comparison.candidate.initialCost,
      originals.get("candidate-0").cost,
    );
    const failed = structuredClone(originals.get("candidate-0"));
    for (const row of failed.cases) failCase(failed, row);
    writePrivateReport(paths.candidate[0], toJson(failed), "quality-v2");
    const rejected = spawnSync(process.execPath, [cli, "compare", manifest], {
      encoding: "utf8",
    });
    assert.equal(rejected.status, 1);
    const result = JSON.parse(rejected.stdout);
    assert.equal(result.candidate.metrics.resolutionRate, 0);
    assert.equal(result.candidate.criticalAllPass, 0);
    assert.equal(
      result.tasks.filter((t) => t.change === "regressed").length,
      18,
    );
    assert.equal(result.releaseGate, false);
    writePrivateReport(
      paths.candidate[0],
      toJson(originals.get("candidate-0")),
      "quality-v2",
    );
    const mapping = join(root, "blind-key.json");
    const blinded = JSON.parse(
      execFileSync(process.execPath, [cli, "blind", manifest, mapping], {
        encoding: "utf8",
      }),
    );
    const keys = JSON.parse(readFileSync(mapping, "utf8"));
    assert.equal(
      blinded.length,
      2 * (holdoutCases.length + 2 * criticalCaseIds.length),
    );
    assert.equal(keys.length, blinded.length);
    assert.equal(new Set(keys.map((row) => row.reviewId)).size, keys.length);
    for (const item of blinded) {
      assert.equal(Object.hasOwn(item, "model"), false);
      const key = keys.find((row) => row.reviewId === item.reviewId);
      assert.ok(key);
      const original = [...originals.values()].find(
        (report) =>
          report.models.LLM_MODEL_ID === key.model &&
          report.startedAt === key.report,
      );
      assert.ok(original);
      const selected = original.cases.find((row) => row.id === key.id);
      assert.ok(selected);
      assert.equal(item.question, selected.question);
      assert.deepEqual(item.expected, selected.expected);
      assert.equal(item.answer, selected.answer.text);
      assert.deepEqual(item.citations, selected.answer.citations);
    }
  }));
