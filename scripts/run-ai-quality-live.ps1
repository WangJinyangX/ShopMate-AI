param(
  [Parameter(Mandatory)]
  [ValidatePattern('^[a-z0-9][a-z0-9-]{0,37}$')]
  [string]$Batch,
  [Parameter(Mandatory)]
  [ValidateSet('gpt-6-luna', 'gpt-6-sol')]
  [string]$Model,
  [Parameter(Mandatory)]
  [ValidatePattern('^[a-z0-9][a-z0-9._-]{0,60}$')]
  [string]$ImageTag,
  [string]$EvidenceDirectory = '.delivery/ai-evaluation',
  [ValidateSet('holdout','aftersales')]
  [string]$Suite = 'holdout',
  [ValidatePattern('^[HW]\d{2}(,[HW]\d{2})*$')]
  [string]$CaseIds
)

$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $PSScriptRoot
Push-Location $projectDir
try {
  $evidence = (New-Item -ItemType Directory -Path $EvidenceDirectory -Force).FullName
  $report = Join-Path $evidence "$Batch.json"
  if (Test-Path -LiteralPath $report) { throw 'The batch report already exists' }
  $gatewayTokenFile = Join-Path $evidence 'proxy-token'
  if (-not (Test-Path -LiteralPath $gatewayTokenFile)) {
    [IO.File]::WriteAllText($gatewayTokenFile, [Guid]::NewGuid().ToString('N'))
  }

  $composeProject = "shopmate-eval-$Batch"
  $env:AI_ACCEPTANCE_PROXY_TOKEN = [IO.File]::ReadAllText($gatewayTokenFile)
  $env:AI_ACCEPTANCE_BUDGET_PATH = $evidence
  $env:AI_ACCEPTANCE_LEDGER_BATCH = $Batch
  $env:ACCEPTANCE_TAG = $ImageTag
  $env:ACCEPTANCE_LEGACY_COMMANDS = 'false'
  $env:APP_PORT = '18145'
  $env:APP_ORIGINS = 'http://127.0.0.1:18145'
  $env:ADMIN_PASSWORD = 'OfflineEval123!'
  $env:LLM_MODEL_ID = $Model
  $env:AI_ACCEPTANCE_ALLOWED = '1'
  $env:PLAYWRIGHT_BASE_URL = $env:APP_ORIGINS
  $env:E2E_ADMIN_PASSWORD = $env:ADMIN_PASSWORD
  $env:AI_ACCEPTANCE_CONTAINER = "$composeProject-api-1"
  $env:AI_ACCEPTANCE_PROXY_URL = 'http://127.0.0.1:18102'
  $env:AI_QUALITY_MODE = 'live'
  $env:AI_QUALITY_SUITE = $Suite
  $env:AI_QUALITY_CASE_IDS = $CaseIds
  $env:AI_ACCEPTANCE_REPORT = $report
  $compose = @(
    'compose', '-p', $composeProject, '-f', 'compose.yaml',
    '-f', 'deploy/compose/compose.acceptance.yaml', '-f', 'deploy/compose/compose.quality-live.yaml'
  )
  # Each batch owns a new synthetic stack. The budget bind mount outlives it.
  foreach ($resource in 'container','network','volume') {
    $list = @('ls','-q')
    if ($resource -eq 'container') { $list += '-a' }
    $existing = & docker $resource @list --filter "label=com.docker.compose.project=$composeProject"
    if ($LASTEXITCODE -ne 0 -or $existing) { throw "Batch project is not empty: $composeProject" }
  }
  $existingNetworks = & docker network ls --format '{{.Name}}'
  if ($LASTEXITCODE -ne 0 -or $existingNetworks -contains "${composeProject}_default") { throw 'Batch network must not exist' }
  $existingVolumes = & docker volume ls -q
  if ($LASTEXITCODE -ne 0 -or $existingVolumes -contains "${composeProject}_api_data" -or $existingVolumes -contains "${composeProject}_acceptance_backups") {
    throw 'Batch volumes must not exist'
  }
  $evaluationExit = 1
  try {
    & docker @compose up -d --no-build --pull never --wait
    if ($LASTEXITCODE -ne 0) { throw 'Live evaluation deployment failed to start' }
    & node backend/scripts/ai/ai-quality.mjs
    $evaluationExit = $LASTEXITCODE
  } finally {
    & docker @compose down --volumes
    if ($LASTEXITCODE -ne 0) { throw "Check remaining isolated resources for $composeProject" }
  }
  exit $evaluationExit
} finally {
  Pop-Location
}
