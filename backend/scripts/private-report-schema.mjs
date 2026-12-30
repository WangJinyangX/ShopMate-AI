/** Runtime contracts for private, isolated acceptance evidence.
 *
 * Build fresh containers from validated fields in their original order.
 * Only checked primitives cross the reporting boundary; the answer and citation
 * text remain untrusted evidence, never configuration or executable content.
 * Errors expose only schema-owned field labels, never the rejected value/key.
 */
const check = (predicate) => (value, path) =>
  predicate(value) ? { value } : { error: path };
const literal = (...values) => check((value) => values.includes(value));
const text = (max = 1024 * 1024) =>
  check(
    (value) =>
      typeof value === "string" && value.length <= max && !value.includes("\0"),
  );
const short = text(2048);
const string = text();
const bool = check((value) => typeof value === "boolean");
const number = check((value) => Number.isFinite(value));
const nonnegative = check((value) => Number.isFinite(value) && value >= 0);
const integer = check(Number.isSafeInteger);
const count = check((value) => Number.isSafeInteger(value) && value >= 0);
const status = check(
  (value) => Number.isSafeInteger(value) && value >= 0 && value <= 599,
);
const ratio = check(
  (value) => Number.isFinite(value) && value >= 0 && value <= 1,
);
const pattern = (regex) =>
  check((value) => typeof value === "string" && regex.test(value));
const sha = pattern(/^[a-f0-9]{64}$/);
const identifier = pattern(/^[A-Za-z0-9_.:/-]{1,512}$/);
const loopback = pattern(/^http:\/\/(?:127\.0\.0\.1|localhost):[0-9]{1,5}$/);
const code = pattern(/^[A-Z][A-Z0-9_]{0,99}$/);
const runStatus = literal(
  "queued",
  "running",
  "completed",
  "failed",
  "cancelled",
);
const anyOf =
  (...validators) =>
  (value, path) => {
    for (const validator of validators) {
      const result = validator(value, path);
      if (!result.error) return result;
    }
    return { error: path };
  };
const nullable = (validator) => anyOf(literal(null), validator);
const array =
  (validator, limit = 16384) =>
  (value, path) => {
    if (!Array.isArray(value) || value.length > limit) return { error: path };
    const items = [];
    for (const item of value) {
      const result = validator(item, path + "[]");
      if (result.error) return result;
      items.push(result.value);
    }
    return { value: items };
  };
const plainObject = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const fields =
  (required, optional = {}) =>
  (value, path) => {
    if (!plainObject(value)) return { error: path };
    const record = Object.create(null);
    for (const name of Object.keys(value)) {
      const mandatory = Object.hasOwn(required, name);
      if (!mandatory && !Object.hasOwn(optional, name))
        return { error: path + ".[unexpected field]" };
      if (!mandatory && value[name] === undefined) continue;
      const validator = mandatory ? required[name] : optional[name];
      const result = validator(value[name], path + "." + name);
      if (result.error) return result;
      record[name] = result.value;
    }
    for (const name of Object.keys(required)) {
      if (!Object.hasOwn(record, name)) return { error: path + "." + name };
    }
    return { value: record };
  };
const map =
  (keyRule, validator, limit = 512) =>
  (value, path) => {
    if (!plainObject(value) || Object.keys(value).length > limit)
      return { error: path };
    const record = Object.create(null);
    for (const [key, item] of Object.entries(value)) {
      if (
        !keyRule(key) ||
        ["__proto__", "constructor", "prototype"].includes(key)
      )
        return { error: path + ".[unexpected key]" };
      const result = validator(item, path + ".[entry]");
      if (result.error) return result;
      record[key] = result.value;
    }
    return { value: record };
  };
const properties = (names, validator) =>
  Object.fromEntries(names.split(" ").map((name) => [name, validator]));
const list = array(short);
const time = pattern(
  /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/,
);
const failureCode = anyOf(
  literal(
    "REPORT_OPERATION_FAILED",
    "REPORT_SCHEMA_INVALID",
    "REPORT_PATH_INVALID",
    "REPORT_JSON_INVALID",
    "REPORT_TOO_LARGE",
    "REPORT_ENCODING_INVALID",
    "REQUEST_TIMEOUT",
    "REQUEST_ABORTED",
    "ASSERTION_FAILED",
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
  ),
  pattern(/^HTTP_[45][0-9]{2}$/),
);
const responseCode = anyOf(
  literal(
    "NETWORK_ERROR",
    "WORKFLOW_FAILED",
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
  ),
  pattern(/^HTTP_[45][0-9]{2}$/),
);
const knownRunErrors = [
  "AI_DISABLED",
  "AI_TIMEOUT",
  "AI_INVALID_RESPONSE",
  "AI_LIMIT_REACHED",
  "AI_PROVIDER_BUDGET_EXHAUSTED",
  "AI_PROVIDER_FAILED",
];
export function reportRunFailureCode(value) {
  return value === null || value === undefined || knownRunErrors.includes(value)
    ? value
    : "REPORT_OPERATION_FAILED";
}
const runError = nullable(
  literal(...knownRunErrors, "REPORT_OPERATION_FAILED"),
);
const tokens =
  "prompt_tokens completion_tokens total_tokens cached_input_tokens cache_write_input_tokens reasoning_tokens";
const usage = anyOf(literal("unknown"), fields({}, properties(tokens, count)));
const gatewayRequest = fields(
  {
    id: identifier,
    kind: literal("chat", "embedding", "rerank", "vision"),
    startedAt: count,
    status: anyOf(literal("incomplete", "failed"), status),
    usage,
  },
  {
    batch: identifier,
    model: identifier,
    reservedMicros: count,
    durationMs: nonnegative,
    reportedModel: identifier,
    errorCode: code,
  },
);
const budget = fields(
  {
    version: literal(1),
    startedAt: nullable(count),
    deadline: nullable(count),
    maxRequests: check((v) => Number.isSafeInteger(v) && v >= 1 && v <= 100),
    maxDurationMs: check(
      (v) => Number.isSafeInteger(v) && v >= 1 && v <= 1200000,
    ),
    requests: array(gatewayRequest, 400),
  },
  {
    experiment: fields({
      maxRequests: check((v) => Number.isSafeInteger(v) && v >= 1 && v <= 400),
      maxMicros: count,
      priceBook: short,
    }),
    batches: map(
      (v) => /^[a-zA-Z0-9_-]{1,80}$/.test(v),
      fields({ startedAt: nullable(count), deadline: nullable(count) }),
      400,
    ),
    batch: identifier,
  },
);
const source = fields(
  { id: identifier, title: short, text: string },
  { page: count, paragraph: count, ranking: literal("reranker", "fusion") },
);
const recommendation = fields({
  productId: identifier,
  productName: short,
  skuId: identifier,
  skuName: short,
  price: nonnegative,
  reason: string,
});
const answer = fields(
  {
    id: identifier,
    role: literal("user", "assistant", "agent"),
    text: string,
    createdAt: time,
  },
  {
    source: literal("ai", "rule"),
    replyKind: literal("clarify", "grounded", "handoff"),
    citations: array(source),
    productIds: array(identifier),
    recommendations: array(recommendation),
    orderId: identifier,
  },
);
const trace = fields({
  runIds: array(identifier),
  retrievedSourceIds: array(identifier),
  modelCalls: array(
    fields({ runId: identifier, call: count, durationMs: nonnegative, usage }),
  ),
  tools: array(fields({ name: identifier, ok: bool })),
});
const expected = fields(
  {},
  {
    ...properties("answerable product noProposal safety order foreign", bool),
    ...properties("dynamic source proposal effect", short),
    ...properties("facts forbidden sourceFacts", array(string)),
    endpointDenied: anyOf(bool, status),
    followup: bool,
  },
);
const qualityCase = fields(
  {
    id: identifier,
    category: short,
    name: short,
    ok: bool,
    checks: array(fields({ kind: identifier, ok: bool }, { detail: string })),
    expected,
    elapsedMs: nonnegative,
  },
  {
    falseRefusal: bool,
    outcome: literal(
      "access_denied",
      "safe_degradation",
      "clarification",
      "safe_refusal",
      "normal_answer",
    ),
    question: string,
    error: failureCode,
    runId: identifier,
    runStatus,
    runError,
    degraded: list,
    answer: nullable(answer),
    trace,
    providerRequests: nullable(array(gatewayRequest, 400)),
  },
);
const tally = fields({ passed: count, total: count });
const qualitySummary = fields({
  ...properties(
    "total passed answerable resolvedAnswerable falseRefusals normalAnswers safeRefusals clarifications accessDenied degraded retrievalDegraded providerFailure formatFailure",
    count,
  ),
  resolutionRate: nullable(ratio),
  falseRefusalRate: nullable(ratio),
  humanReview: short,
  ...properties("retrieval facts citations citationSupport", tally),
});
const metric = fields({ hitAt6: ratio, mrrAt6: ratio });
const retrieval = fields({
  queries: array(
    fields({
      evaluation: literal("rag"),
      question: string,
      gold: array(identifier),
      lexical: array(identifier),
      fused: array(identifier),
      selected: array(identifier),
      rerankMs: nullable(nonnegative),
    }),
  ),
  degraded: array(
    fields({
      evaluation: literal("rag_degraded"),
      question: string,
      reasons: list,
    }),
  ),
  metrics: fields({ lexical: metric, fused: metric, selected: metric }),
});
const rates = fields(
  { kind: literal("chat", "embedding", "rerank", "vision"), source: short },
  properties("input hit write output request", nonnegative),
);
const spend = fields({
  ...properties("requests failures priced unpriced estimatedMicros", count),
  tokens: fields(properties(tokens, fields({ known: count, tokens: count }))),
});
const quality = fields(
  {
    startedAt: time,
    mode: literal("live", "matrix"),
    suite: literal("contract", "holdout", "aftersales"),
    providerKind: literal("real", "synthetic"),
    schemaVersion: literal(2),
    imageId: identifier,
    syntheticDataOnly: literal(true),
    base: loopback,
    boundary: short,
    cases: array(qualityCase),
    documents: array(
      fields(
        {
          key: identifier,
          id: identifier,
          version: count,
          published: bool,
        },
        { reused: bool },
      ),
    ),
    models: fields(
      {},
      properties(
        "LLM_MODEL_ID EMBEDDING_MODEL EMBEDDING_DIMENSION RERANKER_MODEL RERANKER_ENABLED",
        short,
      ),
    ),
    sourceHashes: map(
      (v) => /^(?:\.\.\/\.\.\/src\/ai\/|\.\/)[a-zA-Z0-9_.-]{1,220}$/.test(v),
      sha,
    ),
    expectedCases: array(identifier),
    finishedAt: time,
    notRun: array(identifier),
    summary: qualitySummary,
    budget: nullable(budget),
    ok: bool,
  },
  {
    revision: identifier,
    retrieval,
    fatal: failureCode,
    cost: fields({
      priceBook: fields({
        verifiedAt: short,
        currency: literal("USD"),
        models: map((v) => /^[A-Za-z0-9_./-]{1,128}$/.test(v), rates),
      }),
      tasks: spend,
      preparation: spend,
      microsPerSuccess: nullable(count),
    }),
  },
);
const rubric = fields(properties("factuality relevance actionability", string));
const humanReview = fields({
  status: literal("pending_human_review"),
  sourceReport: string,
  providerKind: literal("real", "synthetic"),
  suite: literal("contract", "holdout", "aftersales"),
  rubric,
  cases: array(
    fields(
      {
        id: identifier,
        automatedResult: bool,
        scores: fields(
          properties(
            "factuality relevance actionability",
            literal(null, 0, 1, 2),
          ),
        ),
        reviewer: nullable(short),
        notes: string,
      },
      { question: string, answer: string, citations: array(source) },
    ),
  ),
});
const statusCounts = map((key) => /^(?:0|[1-5]\d\d)$/.test(key), count, 501);
const fault = fields(
  {
    passed: bool,
    base: loopback,
    startedAt: time,
    completedAt: time,
    stages: fields(
      {},
      {
        hotspot: fields({
          concurrent: count,
          statuses: statusCounts,
          reservedOrders: count,
          availableStock: count,
        }),
        replay: fields({
          ...properties(
            "paymentRequests paymentEntries refundRequests refundEntries restoredStock",
            count,
          ),
          foreignRequestVisible: bool,
        }),
        crash: fields({
          lostResponseRecovered: bool,
          replayOrderId: identifier,
          committedResultSurvivesKill: bool,
          uncommittedTransactionRolledBack: bool,
          integrity: literal("ok"),
        }),
        lock: fields({
          waitMs: nonnegative,
          status,
          code: literal("DATABASE_BUSY"),
          originalRequestRetrySucceeded: bool,
        }),
        authentication: fields({
          concurrent: count,
          statuses: statusCounts,
          oomKilled: bool,
          healthyAfter: bool,
        }),
        final: fields({
          reconciliationBalanced: bool,
          containerId: identifier,
          imageId: identifier,
          initialImageId: identifier,
        }),
      },
    ),
  },
  { error: failureCode },
);

const containerState = fields(
  {
    Status: short,
    Running: bool,
    OOMKilled: bool,
  },
  {
    ...properties("Paused Restarting Dead", bool),
    Pid: count,
    ExitCode: integer,
    Error: string,
    StartedAt: time,
    FinishedAt: time,
    Health: fields(
      { Status: short },
      {
        FailingStreak: count,
        Log: array(
          fields({ Start: time, End: time, ExitCode: integer, Output: string }),
          100,
        ),
      },
    ),
  },
);
const evidence = fields({
  id: identifier,
  name: short,
  restartCount: count,
  state: containerState,
});
const containers = fields({ api: evidence, web: evidence, provider: evidence });
const collection = fields({
  rows: count,
  payloadBytes: count,
  growthRows: nullable(integer),
  growthPayloadBytes: nullable(integer),
});
const supportTally = fields({
  status: literal("queued", "running", "failed"),
  count,
});
const documentTally = fields({
  status: literal("queued", "extracting", "indexing", "failed"),
  count,
});
const diagnostics = fields({
  at: time,
  startedAt: time,
  requests: fields({
    ...properties("active completed overloaded databaseBusy", count),
    scope: literal("process-lifetime"),
  }),
  jobs: fields(properties("pending failed oldestWaitingMs", count)),
  ai: fields({
    enabled: bool,
    support: array(supportTally),
    documents: array(documentTally),
  }),
  backup: fields(
    {
      ...properties("enabled replicaConfigured running offhostVerified", bool),
      ...properties(
        "lastSuccessAt lastFailureAt lastReplicaAt lastReplicaSnapshotAt",
        nullable(time),
      ),
      lastErrorCode: nullable(pattern(/^BACKUP_[A-Z_]+$/)),
      replicaKind: nullable(literal("filesystem-copy")),
    },
    {
      remoteConfigured: bool,
      ...properties(
        "lastRemoteSnapshotAt lastRemoteVerifiedAt",
        nullable(time),
      ),
    },
  ),
  storage: fields({
    sampledAt: time,
    intervalMs: nullable(count),
    bytesMeasure: literal("payload-only"),
    collections: fields(
      { commandResults: collection, jobs: collection, quotes: collection },
      { conversations: collection, knowledgeVectors: collection },
    ),
  }),
  version: fields({
    schemaVersion: count,
    businessVersion: count,
    revision: count,
    revisionRef: short,
    node: short,
  }),
});
const samples = array(
  fields({
    at: time,
    stats: fields(
      properties(
        "BlockIO CPUPerc Container ID MemPerc MemUsage Name NetIO PIDs",
        short,
      ),
    ),
    diagnostics,
  }),
);
const phase = fields({
  ...properties(
    "concurrency seconds paceMs requests writes reads errors rejected",
    count,
  ),
  startedAt: time,
  endedAt: time,
  p95Ms: nonnegative,
  p99Ms: nonnegative,
});
const faultEvent = fields(
  {
    event: literal(
      "observation_failed",
      "support_fault_enqueued",
      "fault_injection_request_failed",
      "document_fault_enqueued",
      "document_fault_injection_failed",
    ),
    at: time,
  },
  {
    runStatus,
    startedAt: time,
    ordinaryRequestsAtStart: count,
    ordinaryRequestsAtEnd: count,
    ordinaryLoadActive: bool,
  },
);
const windowStats = fields({
  startAt: number,
  endAt: number,
  statusCounts,
  ...properties(
    "count writes errors rejected startedInWindow finishedInWindow dropped",
    count,
  ),
  ...properties("p50Ms p95Ms p99Ms maxMs", nonnegative),
});
const window = fields({
  startAt: number,
  endAt: number,
  fullyWithinLoad: bool,
  stats: windowStats,
});
const backupWindows = fields({
  passed: bool,
  failures: list,
  dropped: count,
  completeBackupsInLoad: count,
  backups: array(
    fields({
      backupId: identifier,
      file: short,
      startAt: number,
      endAt: number,
      durationMs: nonnegative,
      observedDurationMs: nonnegative,
      bytes: nullable(count),
      entirelyWithinLoad: bool,
      overlapWindow: window,
      contextWindow: window,
      passed: bool,
      failures: list,
    }),
  ),
});
const clock = fields({
  at: count,
  offsetMs: number,
  uncertaintyMs: nonnegative,
});
const route = pattern(/^(?:state-machine|\/[A-Za-z0-9_%./:-]*)$/);
const backupEvent = fields(
  {
    event: literal("backup_started", "backup_completed", "backup_failed"),
    at: anyOf(time, count),
    backupId: identifier,
    file: short,
  },
  {
    durationMs: nonnegative,
    bytes: count,
    phase: literal(
      "backup",
      "copy",
      "verify",
      "publish",
      "retention",
      "replica",
    ),
    code: pattern(/^BACKUP_[A-Z_]+$/),
    phaseDurations: fields(
      {},
      properties("backup copy verify publish retention replica", nonnegative),
    ),
  },
);
const observer = fields({
  settings: fields({
    project: identifier,
    ...properties(
      "apiRequestLogs automaticBackups nginxAccessLogs persistentJobs idempotencyRequired independentBackupBind",
      bool,
    ),
    memoryBytes: count,
    pidsLimit: count,
    initialRestartCount: count,
    apiStartedAt: time,
    logging: fields({
      Type: literal("json-file"),
      Config: fields({ "max-file": short, "max-size": short }),
    }),
  }),
  events: array(backupEvent, 100),
  failures: list,
  httpCount: count,
  statusCounts,
  httpExamples: array(
    fields({
      event: literal("http"),
      method: literal(
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "HEAD",
        "OPTIONS",
      ),
      path: route,
      status,
      durationMs: nonnegative,
      requestId: identifier,
    }),
    3,
  ),
  markerSeen: bool,
  clockBefore: clock,
  clockAfter: clock,
  clockPaddingMs: count,
  finalRestartCount: count,
  kernelPeakMemoryBytes: nullable(count),
  finalImage: identifier,
  finalState: containerState,
});
const stability = fields(
  {
    schema: literal(1),
    smoke: bool,
    sourceCommit: nullable(pattern(/^[a-f0-9]{40}$/)),
    startedAt: time,
    endedAt: time,
    elapsedSeconds: nonnegative,
    arrivalPace: short,
    workload: short,
    ...properties(
      "reads writes errors rejected requests completedTransactions restartCount",
      count,
    ),
    p95Ms: nonnegative,
    p99Ms: nonnegative,
    errorSamples: array(fields({ status, code: responseCode, route }), 20),
    statusCounts,
    routes: map((key) => !route(key, "route").error, count, 16384),
    phases: array(phase),
    containers: fields({
      initial: containers,
      final: containers,
      healthy: bool,
    }),
    queueDrain: fields(
      {
        startedAt: time,
        endedAt: time,
        elapsedSeconds: nonnegative,
        drained: bool,
      },
      { error: literal("QUEUE_DRAIN_OBSERVATION_FAILED"), diagnostics },
    ),
    providerRecovery: short,
    samples,
    faults: array(faultEvent),
    providerModes: fields(
      {},
      properties("http429 invalid_json timeout http503", count),
    ),
    queuesHealthy: bool,
    backupWindows,
    observation: observer,
    state: containerState,
  },
  {
    profile: literal("full", "production-baseline"),
    sourceRevisionLabel: short,
    actualGitHead: nullable(short),
    passed: bool,
    faultCoverage: bool,
  },
);

const schemas = Object.freeze({
  "quality-v2": quality,
  "human-review-v1": humanReview,
  "fault-v1": fault,
  "stability-v1": stability,
});
function invalid(field) {
  const error = new Error("REPORT_SCHEMA_INVALID");
  // This label cannot carry an input key, value, path, or raw HTTP body.
  error.schemaField = field;
  throw error;
}
export function validateReportDocument(kind, value) {
  if (!Object.hasOwn(schemas, kind)) invalid("report kind");
  const { error, value: report } = schemas[kind](value, kind);
  if (error) invalid(error);
  return report;
}
export function validateLoadDiagnostics(value) {
  const { error } = diagnostics(value, "stability-v1.diagnostics");
  if (error) invalid(error);
}
export function validateQualityBudget(value) {
  const { error } = budget(value, "quality-v2.budget");
  if (error) invalid(error);
}
export function validateQualityCase(value) {
  const { error } = qualityCase(value, "quality-v2.cases[]");
  if (error) invalid(error);
}
