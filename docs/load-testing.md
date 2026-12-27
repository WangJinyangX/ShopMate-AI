# 隔离负载与数据核对

演示数据、真实外部服务与压测项目必须分开。先完成[本地依赖安装](development.md#本地开发)，检查端口、项目名和卷没有占用。使用新终端并清除可能覆盖模板的供应商变量。测试密码只用于一次性合成环境。

在 backend 目录设置 RECONCILIATION_BENCHMARK_ALLOWED=1 后运行 node --import tsx scripts/load/reconciliation-load.ts。它创建独立文件库，核对 1,000、10,000、50,000 笔订单，并行记录健康请求的时延。结束后只保留最近一次成功的对账报告。这些样本无法衡量并发支付容量。

## 复跑

仅对新项目、新卷执行造数；已有环境不要反复运行造数脚本。以下示例使用专用验收凭据，与日常 `.env` 无关。Linux 绑定目录须先按 README 设置 UID 1000 写权限。以下命令使用 PowerShell 7.3 或更新版本。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$stabilityProject = 'shopmate-reliability-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$env:ACCEPTANCE_TAG = $stabilityProject
$env:VCS_REF = (git rev-parse HEAD).Trim()
$env:APP_PORT = '18096'
$env:APP_ORIGINS = 'http://127.0.0.1:18096'
$env:ADMIN_USERNAME = 'stability_owner'
$env:ADMIN_PASSWORD = 'AcceptanceAdmin123!'
$env:LOAD_ADMIN_USERNAME = $env:ADMIN_USERNAME
$env:LOAD_ADMIN_PASSWORD = $env:ADMIN_PASSWORD
$env:LOAD_PASSWORD = 'AcceptanceUser123!'
$env:LOAD_TEST_ALLOWED = '1'
$env:LOAD_HISTORY = '10000'
$env:BACKUP_PATH = Join-Path (Get-Location) ".delivery/$stabilityProject/backups"
$env:REPLICA_PATH = Join-Path (Get-Location) ".delivery/$stabilityProject/replica"
New-Item -ItemType Directory -Force $env:BACKUP_PATH,$env:REPLICA_PATH | Out-Null
$stabilityCompose = @('--env-file','.env.example','-p',$stabilityProject,'-f','compose.yaml','-f','deploy/compose/compose.production-load.yaml','-f','deploy/compose/compose.stability.yaml')
docker compose @stabilityCompose build api web
docker compose @stabilityCompose run --rm --no-deps -e LOAD_TEST_ALLOWED -e LOAD_HISTORY -e LOAD_PASSWORD api node --import tsx scripts/load/seed-stability.ts
# 服务启动前捕获基线；命令仅输出数量和摘要。
$baseline = docker compose @stabilityCompose run -T --rm --no-deps -e LOAD_TEST_ALLOWED api node --import tsx scripts/load/verify-stability.ts --database /app/data/shopmate.sqlite --capture-baseline
$baseline | ConvertFrom-Json | Out-Null
$baselinePath = Join-Path (Get-Location) ".delivery/$stabilityProject/baseline.json"
$baseline | Set-Content -LiteralPath $baselinePath -Encoding utf8NoBOM
docker compose @stabilityCompose up -d --wait
$env:LOAD_BASE_URL = $env:APP_ORIGINS
$env:LOAD_CONTAINER = "$stabilityProject-api-1"
$env:LOAD_REPORT = Join-Path (Get-Location) ".delivery/$stabilityProject/load.json"
Push-Location backend
try {
  node --import tsx scripts/load/stability-load.ts
} finally {
  Pop-Location
}
docker cp $baselinePath "${env:LOAD_CONTAINER}:/tmp/baseline.json"
docker exec -e LOAD_TEST_ALLOWED=1 $env:LOAD_CONTAINER node --import tsx scripts/load/verify-stability.ts --database /app/data/shopmate.sqlite --baseline /tmp/baseline.json
```

命令失败时先定位问题，保留必要证据后按下文清理。核对结果须结合负载各阶段的退出状态判断。`STABILITY_SMOKE=1` 用于短时脚本检查；两小时验收使用完整运行方式。备份、副本和离线恢复操作见运维手册，所有目标必须为新的验收路径。

复现负载中的备份时，在另一终端设置相同 `LOAD_CONTAINER`，确认已处于相应阶段且上一轮备份完成后执行。例子为50并发阶段；另外两次分别传 `5-clients`、`20-clients-endurance`。该工具只回拨隔离库中的成功时间，不能对日常库执行，也不应通过更改生产间隔替代。

```powershell
$target = $env:LOAD_CONTAINER
if ($target -notmatch '^shopmate-reliability-[a-z0-9-]+-api-1$') { throw 'Isolated target required' }
$info = (docker inspect $target | ConvertFrom-Json)[0]
if ($LASTEXITCODE -ne 0 -or $info.Config.Labels.'shopmate.acceptance' -ne 'production-load' -or
    $info.Config.Labels.'com.docker.compose.project' -ne $target.Substring(0,$target.Length-6)) {
  throw 'Isolation labels do not match'
}
docker exec -e LOAD_TEST_ALLOWED=1 $target node scripts/load/force-backup-due.mjs 50-clients
if ($LASTEXITCODE -ne 0) { throw 'Schedule simulation failed' }
```

## 结束与清理

仅对上面新建的独立项目执行清理。保留核对结果后，用同一组参数运行 `docker compose @stabilityCompose down --volumes`，核对两个镜像的独占测试标签后移除。成功、失败或中断后均需检查。先确认没有恢复依赖，再回收对应的合成备份、恢复副本和测试日志。预算账本、业务库及日常备份不在本流程内。

较轻的单账号压测使用 compose.yaml 和 deploy/compose/compose.production-load.yaml 两层，保留日志和自动备份。新项目用 scripts/load/seed-load.ts 造 0 或 10,000 笔历史记录，用 scripts/load/prepare-load-backups.ts 准备备份窗口。设置 `LOAD_OBSERVE_BACKUPS=1` 和隔离 API 的 `LOAD_CONTAINER` 才会采集并核验备份窗口。负载从宿主机 backend 下运行 scripts/load/load.ts。最后将 [只读守恒检查](../backend/scripts/load/verify-load-invariants.mjs) 输入隔离容器的 Node 进程，核对 21 项约束。详见[历史测量条件](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/default-config-acceptance.md)。
