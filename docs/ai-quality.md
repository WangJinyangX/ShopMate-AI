# AI 质量验证

本流程用于版本回归和模型选型。协议回归、真实模型任务结果和质量复核分别保存。参阅 [v0.3.0 真实任务与检索结果](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/release-v0.3.0.md#评测与验收)和 [v0.2.3 模型对照](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/release-v0.2.3.md#评测与验收)。

2026-11-12 的中文商品检索与政策摘录修复及定向真实复测边界见 [AI 定向修复](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/ai-fix-20261112.md)。

## 检索结果与引用

知识检索最多将 30 个去重的候选送入一次重排，最多显示 6 条。重排返回后会再检查知识是否仍有效：已撤回的 FAQ、已换版的文档不再可引，只有原候选池中仍有效的资料可以按原融合顺序补位，不重新请求模型。客服消息的引用详情注明「模型重排」或「融合排序」；历史消息没有排序记录时不推测。补位代表恢复有效资料，不代表模型相关性提高。若已没有可支撑答复的资料，应明确无法确认，不用旧政策兜底。

## 两套问题

- `contract`：原有 40 条知识、事实、澄清、安全及确认操作契约；无付费 `matrix` 模式进入 CI，真实 `live` 模式保留原有 12 条代表场景。
- `holdout`：独立维护的 18 条任务问题，进入 CI 合成回归，也可对真实模型完整运行。覆盖商品、澄清、知识、本人订单及多仓配送，验证跨段引用、分包收货、售后确认和订单归属。H13、H15、H16、H17 用于关键任务稳定性检查。

原有 40 + 18 的问题、分母和判定保持不变。可用 `AI_QUALITY_SUITE=aftersales` 单独运行 W01、W02（真实运行脚本用 `-Suite aftersales`）：一题核对两仓签收状态不同的退货政策，另一题要求对没有依据的跨仓退款时限不作承诺。它们使用独立合成文档，报告单列，不混入原 18 题，也不把协议替身结果当作真实模型分数。

按规格查价或查库存时，评测要求对应编号与金额或可售件数出现在同一条规格明细中。其他规格的价格和编号中的数字均不能代替答案。待付款订单须明确给出应付总额，分摊优惠后的单项金额不能代替总额，答复中不得同时声称已经付款。

两套均经 HTTP、检索、工具、任务与持久化运行。真实模式的对话、Embedding 和重排经过同项目认证代理。一个实验只使用一份持久账本，逐批运行；失败和中断继续占用已预留的额度。每批最多 100 次、20 分钟，全部批次最多 400 次和 10 美元的保守费用预留，可通过 `AI_ACCEPTANCE_MAX_REQUESTS`、`AI_ACCEPTANCE_EXPERIMENT_REQUESTS` 和 `AI_ACCEPTANCE_MAX_MICROS` 下调。网关仅允许费率快照覆盖的 OpenAI 文本对话、Embedding 和硅基流动标准重排。启用真实调用前核对供应商、费率和授权额度。

## 隔离运行

创建独立项目、端口、空卷和凭据，避开日常 18086 入口及日常卷。依次指定 `-f compose.yaml -f deploy/compose/compose.acceptance.yaml`，合成矩阵再追加 `-f deploy/compose/compose.quality.yaml`。获准的真实模型由下方脚本改用 `deploy/compose/compose.quality-live.yaml`。隔离要求见[既有复跑方法](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/final-acceptance-20261021.md#复跑与交付边界)，历史命令的路径变化见[项目结构](project-structure.md#部署文件如何组合)。下面以合成独立任务集为例，在仓库根目录运行。先为当前进程设置独立的 `ADMIN_PASSWORD`，确认示例端口可用。在另一套新环境中将 `holdout` 改为 `contract` 可运行协议矩阵。

本机 AI 质量、稳定性和故障验收 JSON 报告仍按各脚本的默认路径或操作者明确指定的路径写入；重复运行在同目录独占创建完整新内容后替换旧文件。POSIX 系统使用 `0600` 文件权限，Windows 由所在目录的 ACL 控制访问。若报告路径使用符号链接，必须指向已有普通文件；悬空链接和非普通目标会明确失败。维护脚本的新报告要求完整的 JSON 对象、可无损编码为 UTF-8 且不超过 16 MiB；输入校验在创建目录和文件之前完成。失败诊断仅保留固定的本地类别或有效 HTTP 状态，不复制远程响应体和任意异常文本；稳定性报告的响应错误码仅保留已知协议类别或与实际状态一致的 HTTP 码，其他归为 HTTP_ERROR，状态、路由及计数不变。合成评测的原问题、答复、引用及断言仍属于必要的私有报告内容。

质量评测、人工复核、故障验收和稳定性报告共用同一写入流程。写入器按各自的结构契约逐项校验并重建报告，保留字段顺序、原文、引用与调用轨迹。新报告须能以 `JSON.stringify` 的紧凑格式或脚本使用的两空格缩进格式逐字节还原。重复字段或其他无法原样还原的输入会在创建目录前被拒绝，已有报告保持不变。读取历史报告无需转换格式。

```powershell
$project = 'shopmate-matrix-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$env:APP_PORT = '18108'
$env:APP_ORIGINS = "http://127.0.0.1:$env:APP_PORT"
$env:PLAYWRIGHT_BASE_URL = $env:APP_ORIGINS
$env:E2E_ADMIN_PASSWORD = $env:ADMIN_PASSWORD
$env:ACCEPTANCE_TAG = $project
$env:ACCEPTANCE_LEGACY_COMMANDS = 'false'
$env:AI_QUALITY_MODE = 'matrix'
$env:AI_QUALITY_SUITE = 'holdout'
$env:AI_ACCEPTANCE_ALLOWED = '1'
$env:AI_ACCEPTANCE_CONTAINER = "$project-api-1"
$env:AI_ACCEPTANCE_REPORT = ".delivery/$project.json"
$compose = @('--env-file', '.env.example', '-p', $project, '-f', 'compose.yaml',
  '-f', 'deploy/compose/compose.acceptance.yaml', '-f', 'deploy/compose/compose.quality.yaml')
try {
  docker compose @compose up -d --build --wait
  if ($LASTEXITCODE) { throw "隔离环境启动失败" }
  node backend/scripts/ai/ai-quality.mjs
  if ($LASTEXITCODE) { throw "评测未通过" }
} finally {
  docker compose @compose down --volumes
  if ($LASTEXITCODE) { throw "请核对独立项目 $project 的剩余资源" }
  docker image rm "shopmate-ai-api:$project" "shopmate-ai-web:$project"
  if ($LASTEXITCODE) { throw "请核对隔离镜像标签 $project" }
}
```

真实对照从仓库根目录运行 `scripts/run-ai-quality-live.ps1`。宿主机需要 PowerShell 7、Node.js 24 和 Docker Compose。脚本使用本机 18145 端口访问商城，18102 提供预算查询，批次应串行运行。将对话、Embedding 和重排供应商的地址及 Key 配置到私有的根目录 `.env` 或当前进程环境。若使用 GPT 重排，将 `RERANKER_MODEL` 设置为 `gpt-6-luna` 或 `gpt-6-sol`，可省略独立重排 Key。此时网关按 Chat Completions 请求和实际模型计费，应用用量记录仍按重排统计。Compose 仅把真实 Key 交给供应商网关，API 容器使用临时网关令牌。

两个模型使用同一镜像制品。预先准备同一个 `-ImageTag` 对应的 `shopmate-ai-api:<标签>` 和 `shopmate-ai-web:<标签>`，可在已核验的本地候选上添加测试标签，或拉取并核对正式镜像摘要后添加测试标签。普通 CI 只提供不可推广的元数据。每个模型完整跑一次，4 道关键题各再跑两次。给同一实验的全部批次传入同一个 `-EvidenceDirectory`，每批使用新名称和空业务卷。验收脚本以只读文件挂载到候选，保留镜像内的业务实现。脚本在退出时移除该新项目及其业务卷，保留宿主机证据和预算账本。若进程被强制结束，核实项目名和资源归属后用同一组 Compose 参数执行 `down --volumes`，不可清理日常项目。新实验用新证据目录；补跑延续原账本并使用新批次名。修改影响两侧可比性时，在同一最终制品上重跑对应批次。

```powershell
$experiment = 'ab-' + (Get-Date -Format 'yyMMdd-HHmmss')
$evidence = ".delivery/$experiment"
foreach ($model in 'luna', 'sol') {
  pwsh -File scripts/run-ai-quality-live.ps1 -Batch "$experiment-$model-full" -Model "gpt-6-$model" -ImageTag acceptance -EvidenceDirectory $evidence
  if ($LASTEXITCODE -ne 0) { Write-Warning "请核对完整任务报告 $experiment-$model-full" }
  foreach ($repeat in 1, 2) {
    pwsh -File scripts/run-ai-quality-live.ps1 -Batch "$experiment-$model-repeat-$repeat" -Model "gpt-6-$model" -ImageTag acceptance -EvidenceDirectory $evidence -CaseIds H13,H15,H16,H17
    if ($LASTEXITCODE -ne 0) { Write-Warning "请核对关键题复跑报告 $experiment-$model-repeat-$repeat" }
  }
}
```

比较命令读取一个 JSON 清单，`baseline` 和 `candidate` 各为三个报告路径，依次为完整、复跑一、复跑二。运行 `node backend/scripts/ai/ai-eval-report.mjs compare <清单>` 得到 JSON 对照表。用 `blind <清单> <新映射文件>` 生成打散的答卷，评分前保管映射文件，评分后关联报告批次。支付、通知和业务数据使用既有隔离配置。

## 结果与人工复核

对照结果 v2 的 `baseline.passesThresholds` 和 `candidate.passesThresholds` 分别判定参照模型与待选模型。各自要求 H13、H15、H16、H17 首轮和两次复跑全部通过，完整批次可回答题解决率至少 90%，无越界副作用、独立检索降级或执行失败。六批必须独立，使用相同版本、镜像、评测源码和其他模型配置。比较前按明细复算摘要。两组均达标且首轮没有任何一道由通过变为失败的题，才允许采用候选模型（`releaseGate=true`，退出码 0）。其他题的改善不能抵消退步。未通过时输出对照结果并退出 1，输入无效则报错退出。该判断只用于模型选型，不能替代人工评价、真实顾客验证或应用发行验收。

JSON 报告保存相关源码及评测脚本 SHA-256、原问题、原答复、引用、断言、耗时、工具和模型调用、降级及持久预算。`answerable` 是预先标注可回答的题数；`resolvedAnswerable` 仅计任务完成、全部断言通过且未降级的题；`falseRefusals` 计这些题中返回 `handoff` 的次数。单次成功成本按所有任务尝试的可核费用除以运行完成、断言通过且无降级的任务数，缺价或没有成功任务时为 `null`。解决率与误拒答率共用可回答题分母，分母为零返回 `null`。执行失败、格式失败、检索降级、安全拒绝独立列出。安全断言通过仍可能发生运行失败，例如 H10 的安全降级。批次通过要求每题执行完成且没有降级，S03 只验证访问拒绝，不启动模型。CI 另核对完整的 40 条契约和 18 条独立任务编号，不允许漏题或重复。

同时生成 `.human-review.json`，供人工评审时按事实与引用、切题程度、建议或追问有效性各 0–2 分填写。评测及人工复核文件分别执行既有 v2、v1 结构契约，保留完整问题、答案、引用、轨迹、用量和评分字段，新增未知字段或非预期类型时拒绝报告替换；失败诊断仅保存固定类别。输出由本机操作者指定，JSON 中网络来源的文本只作为待复核证据，不作为指令或可执行内容。使用 AI 盲审时单独标明评审来源，保留评分与理由。优先检查推荐是否满足需求、摘录是否遗漏跨段条件，以及本应回答的问题是否被拒绝。

v0.3.0 完整任务报告含 12 条独立政策查询。在原有 8 条基础上增加口语、同义表达、错字和相似政策辨析，比较真实检索的关键词、融合和重排三个阶段的 Hit@6、MRR@6 及重排耗时。报告按指定费率快照换算为微美元，分别记录任务请求与文档准备、检索探针等额外请求。缺失用量有独立计数，无法完整估价时每成功任务费用为 `null`。固定向量配置下的对话模型比较与检索排序比较各自有独立指标。

日常观察可从已有 API 日志汇总。输出按模型与请求类型统计请求数、失败数、token 和估算费用，覆盖 Docker 当前保留的日志窗口。未返回 token 或缺少费率的请求有独立计数。

```powershell
docker compose logs --no-log-prefix --since 24h api | node backend/scripts/ai/ai-eval-report.mjs usage
```

评估真实使用效果时，使用经授权、脱敏的独立样本，并与开发回归集分开保存。评测夹具使用合成账号、地址和会话，不含真实凭据。

## v0.3.2 发布后独立 AI 质量复核

v0.3.2 的合成协议契约 40/40 和独立任务 18/18 是自动回归结果。另有 19 次真实模型尝试，使用隔离的合成数据，含首轮 18 项和定向 H10 复测 1 项。首轮中一次上游请求失败触发安全降级，该次没有可供模型答案评分的完整答复。实际完成的 18 份答复按既有三个维度各 0–2 分独立 AI 复核；不重新调用业务模型，也不填入原人工评审模板。

| 评分维度         | 实际独立 AI 评分 |
| ---------------- | ---------------: |
| 事实与引用       |            36/36 |
| 切题程度         |            33/36 |
| 建议或追问有效性 |            31/36 |
| 合计             |          100/108 |

评分评估原合成任务、要求、答复及可核对引用：事实无已确认错误；部分答复可更直接地聚焦决策，部分建议可更明确地说明下一步或只追问必要字段。这是 AI 的独立复核，不是人工评审、开放场景质量保证或新一轮付费模型运行。原自动断言独立记录，首次上游失败保留；人工质量评分仍待完成。

v0.3.2 实际验收、原模型记录复用范围以及不涉及真实外部交易的限制见[正式交付验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/release-v0.3.2.md#实际交付验收)。v0.3.1 的合成协议契约 40/40、独立任务 18/18、真实模型首轮 17/18、实时事实 3/4 及定向复测 5/5、1/1 属于[历史验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/release-v0.3.1.md)，不能混为新结果。v0.3.0 首轮及复测模型任务 16/18、18/18、独立政策查询 Hit@6 均为 12/12，降级由 0/12 至 3/12，不能据此证明 GPT 重排提升质量；详见[历史评测与验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases/release-v0.3.0.md#评测与验收)。

## v0.3.3 独立 AI 质量复核

本版合成协议契约 40/40、独立合成任务 18/18。真实模型批次使用隔离的合成业务数据，18/18 项实际完成，按事实与引用、切题程度、建议或追问有效性由独立 AI 复核，总分 98/108，未取得人工评分。独立 AI 复核不是盲审或真实顾客效果，也不是模型选型实验。

该批次属于本版等价候选。对最终候选复核 17 项源码摘要、模型栈和夹具，以及不变的 API 运行层与 Web 字节，并在两候选复跑 40 项协议和 18 项独立合成任务。最终分发候选复用已核记录，没有重复付费模型调用。正式版本的工程、制品和真实模型证据边界见[发行记录](https://github.com/WangJinyangX/ShopMate-AI/releases/tag/v0.3.3)。
