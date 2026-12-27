# 项目结构与阅读顺序

项目由 Vue 前端、Express 后端和共享 TypeScript 契约组成，前后端分别管理依赖，没有根目录 npm 工作区。业务数据和权限由后端负责；前端缓存用于页面展示与请求恢复。AI 客服通过后端业务方法执行已确认的操作。

## 目录职责

```text
ShopMate-AI/
├── AGENTS.md                 开发约束、契约与验证入口
├── README.md                 首次部署、能力边界和主要入口
├── .env.example              演示配置模板，实际配置放在 .env
├── .env.production.example   生产配置模板，实际配置放在 .env.production
├── compose.yaml              日常 API/Web 编排
├── backend/
│   ├── Dockerfile            API 镜像及 PDF 工具
│   ├── src/                  HTTP、业务事务、SQLite、AI 与维护逻辑
│   │   ├── ai/               客服会话、知识库、模型调用与文档工作进程
│   │   ├── backup/           自动备份调度、状态与工作进程
│   │   ├── production/       真实资金、账号安全、外部通知物流、图片与远端恢复
│   │   └── reconciliation/   财务核对与只读工作进程
│   ├── scripts/              监控、账号维护和离线恢复
│   │   ├── acceptance/       角色夹具、请求头验证和故障验收
│   │   ├── ai/               合成与真实模型评测
│   │   └── load/             负载、稳定性和数据守恒核验
│   ├── test/                 单元/HTTP 测试及合成 AI 文档样例
│   └── package*.json         后端依赖、锁文件与 npm 命令
├── frontend/
│   ├── Dockerfile            前端构建及 Nginx 镜像
│   ├── nginx/                默认站点与生产反向代理模板
│   ├── src/                  页面、组件、状态、请求恢复和样式
│   ├── public/               商品图片、来源元数据和字体许可
│   ├── e2e/                  Playwright 浏览器测试与辅助代码
│   ├── scripts/              截图与格式检查
│   └── package*.json         前端依赖、锁文件与 npm 命令
├── shared/
│   ├── domain/               两端共享类型、API 契约、规则辅助和演示种子
│   └── testing/              通过受限公开 API 组装验收快照的辅助代码
├── deploy/
│   ├── compose/              独立入口和多场景覆盖编排
│   ├── edge/                 Caddyfile、入口程序及其镜像配方
│   ├── observability/        Prometheus 与 Alertmanager 配置
│   ├── release/manifests/    已审核的发布清单
│   └── systemd/              宿主机监控服务单元
├── scripts/                  仓库检查与宿主机维护脚本
│   └── production/           生产预检、入口验证与发布
├── third_party/              随 API 镜像分发的上游原始许可通知
├── docs/
│   ├── README.md             当前文档、验收报告与历史记录导航
│   ├── releases/             当前版本说明与升级指南
│   └── screenshots/          商城、后台和认证截图
└── .github/workflows/        GitHub Actions 验证
```

前端与后端的 `package-lock.json` 都应保留并随依赖改动提交。`frontend/src/domain/api.ts`、`types.ts` 是共享契约的转出入口，不是多余副本。`shared/testing/` 被后端测试和浏览器验收共同使用。

## 前端源码阅读顺序

1. 从 `frontend/src/main.ts` 和 `App.vue` 看应用初始化，再读 `router.ts`，了解商城、后台与登录入口。后台页面和路由共用 `domain/adminAccess.ts` 判断导航权限。
2. 读 `shared/domain/types.ts`、`api.ts`，掌握两端约定；`shared/domain/seed.ts` 是演示商品和业务初始数据。
3. 读 `frontend/src/services/repository.ts`、`api.ts` 和负责幂等命令与结果核对的 `commands.ts`，理解分领域数据获取、身份与路由范围、缓存同步、请求标识及未知结果恢复。`checkoutRecovery.ts`、`stockRecovery.ts` 处理具体流程恢复，`support.ts` 和 `supportDocuments.ts` 对接客服与知识文档。
4. 读 `frontend/src/stores/shop.ts`，看页面如何订阅数据与会话。业务页面分别在 `views/shop/` 和 `views/admin/`，通用商城组件在 `components/shop/`，后台图片编辑在 `components/admin/`。经营工作台的员工与采购表格分别由 `StaffManagementPanel.vue` 和 `PurchaseOrdersPanel.vue` 展示，表单、权限及请求恢复仍由父页面管理。
5. `frontend/src/domain/` 除契约入口外还包含金额、优惠券、财务、售后和评价等界面计算。公共样式从 `style.css` 进入，商城、后台及业务流程样式在 `styles/`。

追一个购买流程可从 `CheckoutView.vue` 跟到前端 `services/api.ts`，再到后端 `app.ts` 与 `commerce.ts`；服务端校验和事务结果决定最终状态。

## 后端源码阅读顺序

1. `backend/src/index.ts`：打开数据库、初始化管理员、启动 HTTP 服务、定时任务、AI 工作器和自动备份，并处理退出。
2. `app.ts`、`read-routes.ts`：请求来源、认证、权限、参数校验、分领域读取及业务操作入口。相关规则在 `auth.ts`、`permissions.ts`、`validation.ts`。
3. `repository.ts`、`database.ts`、`storage.ts`、`migration.ts`：请求上下文、事务、数据读写、关系存储与迁移；并发版本检查在 `versions.ts`，业务版本常量在 `migration.ts`。
4. `commerce.ts`、`commerce-rules.ts`、`stock-availability.ts`：订单、库存及售后；`catalog.ts` 管商品分类，`marketing.ts` 管营销与会员，`review-query.ts` 为公开评价与后台筛选提供一致的可见性查询，`operations.ts` 管采购、仓储及经营管理，`dashboard.ts` 汇总经营概览，`support.ts` 管规则与人工客服。财务核对模块位于 `reconciliation/`，其中 `reconciliation.ts` 负责精确聚合与核对，`reconciliation-reader.ts`、`reconciliation-worker.ts` 将文件库核对放到独立只读进程。
5. `ai/` 集中管理 AI 客服。`ai/ai-support.ts`、`ai/ai-knowledge.ts`、`ai/ai-provider.ts`、`ai/ai-schema.ts`：AI 会话、提案与确认、文档检索、供应商调用和结构校验；`ai/ai-shopping.ts` 管理预算、配送地区与可售规格，`ai/ai-retrieval.ts` 提供分词及向量排序，文档工作进程入口为 `ai/ai-document-worker.ts`。`ai/ai-answer.ts` 从服务端证据生成事实文案，`ai/ai-budget.ts` 管理北京时间每日配额及工作进程额度协议。
6. `runtime.ts`、`jobs.ts` 管审计、命令结果和持久化任务；`diagnostics.ts` 管受限诊断；维护命令在 `maintenance.ts`。`backup/` 下的 `automatic-backup.ts`、`backup-worker.ts`、`backup-state.ts` 管理自动备份调度、子进程和备份状态。`backend/scripts/admin-password.ts` 是管理员密码维护入口。
7. `production/` 管真实支付与退款、渠道对账、账号验证/MFA、商家协议、物流通知、图片资产与远端备份。读前先核对[架构边界](architecture.md)及[接口总览](api.md)，避免将演示交易入口当作真实渠道 API。

沿一个功能定位相关测试即可：后端在 `backend/test/`，AI、生产、备份和负载测试按子目录查找，测试辅助代码位于 `support/`，合成输入和生成器位于 `fixtures/`，前端逻辑测试与源码同目录，页面流程在 `frontend/e2e/`，服务和夹具通过该目录的 `database.ts` 选择同一个隔离测试库。日常验证命令见[开发与运维](development.md#验证命令)。

## 后端脚本索引

生产 API 镜像保留 `admin-password.ts` 和 `reset-mfa.ts`。数据库备份、校验与恢复入口仍在 `src/maintenance.ts`。角色夹具、评测及负载工具由对应独立 Compose 配置只读挂载指定文件。监控及报告分析在宿主机运行，压测产生的对账数据库随独立工作目录释放，最后一次对账报告写在 `.delivery/reconciliation-load/report.json`。

下表按 `backend/scripts/` 的相对路径列出脚本及关联的夹具生成器。带造数、业务写入或故障注入的工具只用于其文档要求的独立验收环境；不因脚本存在就默认执行。

| 脚本                                                                        | 用途与前提                                                                                                                                                                                                                         |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `admin-password.ts`                                                         | 离线更新管理员密码并撤销旧会话，使用方法见[账号维护](development.md#账号维护)                                                                                                                                                      |
| `monitor.ts`                                                                | 宿主机健康、容器、磁盘、任务和备份观测，可单次或持续运行；配置告警与维护静默见[运行观测](monitoring.md)                                                                                                                            |
| `reset-mfa.ts`                                                              | 离线管理 MFA 恢复；显式数据库、停机标记及恢复码丢失前提见[账号接入](integrations.md#邮件短信与账号验证)                                                                                                                            |
| `acceptance/verify-security-headers.mjs`                                    | 用 `SECURITY_BASE_URL` 指定独立本机验收入口，检查页面／资源／API／404安全头、压缩请求拒绝与后续健康；不使用账号凭据或写入业务数据                                                                                                  |
| `ai/ai-acceptance.mjs`                                                      | 真实供应商 AI 验收，上传合成文档并创建账号/交易，产生模型费用；要求显式开启及独立本机端口，见[AI 验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/ai-acceptance.md) |
| `../test/fixtures/ai/generate-ai-fixtures.py`                               | 重新生成 `backend/test/fixtures/ai/` 合成样例；依赖 Pillow、python-docx、ReportLab 和脚本指定的中文字体                                                                                                                            |
| `acceptance/fault-acceptance.ts`                                            | 独立容器的破坏性故障验收；校验端口、容器标签及写入开关，见[v4 验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/reliability-acceptance.md)                           |
| `load/load.ts`                                                              | 固定并发的读取/购物车混合负载，可结合独立容器记录资源与备份窗口；见[默认配置验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/default-config-acceptance.md)          |
| `load/load-observation.ts`                                                  | 负载驱动共用的有界采样、延迟和备份窗口计算模块，无独立 I/O 或定时器                                                                                                                                                                |
| `load/production-load-observer.ts`                                          | 负载驱动共用的 Docker 资源、日志和备份观测模块，用于核对探测请求标识与备份窗口                                                                                                                                                     |
| `load/seed-load.ts`                                                         | 在新隔离数据库生成负载账号及 0/10000 笔历史订单数据；拒绝复用已有负载账号                                                                                                                                                          |
| `load/prepare-load-backups.ts`                                              | 在隔离服务停机、新备份目录为空时预置 7 份备份，用于保留清理和负载验证                                                                                                                                                              |
| `load/verify-load-invariants.mjs`                                           | 对负载合成数据执行只读守恒核对；仅适用于规定的 0/10000 历史订单数据集                                                                                                                                                              |
| `compare-database-snapshots.mjs`                                            | 使用只读连接和快照事务比较数据库的账户、业务及关系数据，可用于备份/恢复或迁移对照                                                                                                                                                  |
| `migration-rehearsal.ts`                                                    | 输入显式离线快照和新演练目录，只迁移新副本并验证备份、恢复及数据一致性                                                                                                                                                             |
| `load/seed-stability.ts`                                                    | 复用历史负载种子，补充独立用户及工作集，供交易混合稳定性专项验收                                                                                                                                                                   |
| `load/stability-load.ts`                                                    | 有思考时间的多用户交易负载与耐久验收，校验独立 Compose 项目和端口，见[稳定性专项](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/stability-hardening.md)                |
| `load/stability-provider.ts`                                                | 隔离网络中的故障供应商，轮换返回 429、无效 JSON、超时和 503，用于故障隔离验证                                                                                                                                                      |
| `ai/ai-quality.mjs`、`ai/ai-quality-cases.mjs`、`ai/ai-quality-holdout.mjs` | 40 条协议契约与 18 条独立任务，记录事实、来源、权限、确认结果与解决率，见 [AI 质量验证](ai-quality.md)                                                                                                                             |
| `ai/ai-eval-cost.mjs`、`ai/ai-eval-fixture.ts`                              | 真实评测的费用计算与隔离业务夹具                                                                                                                                                                                                   |
| `ai/ai-eval-report.mjs`                                                     | 生成含任务耗时的模型对照和匿名答卷，汇总 API 日志中的模型请求、token 与估算费用                                                                                                                                                    |
| `load/reconciliation-load.ts`                                               | 显式启用后创建独立文件库，测量历史数据增长时的真实核对接口与重叠健康探测，不访问日常库                                                                                                                                             |
| `ai/ai-quality-provider.mjs`、`ai/ai-acceptance-provider.mjs`               | 确定性假服务与真实评测预算代理。真实批次默认最多 100 次、20 分钟，共用实验的 400 次与 10 美元预留上限                                                                                                                              |
| `acceptance/seed-role-maintenance.ts`                                       | 只为显式允许且没有普通用户／订单的新隔离库生成25条失败通知夹具，不是修复工具                                                                                                                                                       |
| `load/verify-stability.ts`                                                  | 对隔离验收数据库捕获基线和只读核验，不迁移、不关闭过期订单、不修复数据                                                                                                                                                             |

`backend/scripts/load/force-backup-due.mjs` 仅在稳定性环境中模拟备份到期，要求核实项目标签、阶段及独立造数结果；其修改行为和隔离限制见[专项复跑说明](load-testing.md#复跑)。常规密码与数据库维护使用 `backend/package.json` 的 `admin:password`、`maintenance` 命令，入口分别位于 `backend/scripts/admin-password.ts` 与 `backend/src/maintenance.ts`。

## 前端脚本索引

| 脚本                                | 用途与输出                                               |
| ----------------------------------- | -------------------------------------------------------- |
| `frontend/scripts/capture.mjs`      | 拍摄商城、商品和已登录后台截图，要求隔离环境的管理员凭据 |
| `frontend/scripts/capture-auth.mjs` | 拍摄用户登录、后台登录和手机注册页面                     |

`frontend/scripts/check-format.mjs` 负责 Git 文件范围内的格式检查。上述截图工具使用 Playwright，Windows 默认启动 Edge。请通过 `PLAYWRIGHT_BASE_URL` 显式指定隔离站点根地址。两个 capture 脚本在 `.delivery/screenshots/` 下各自更新一组输出。

根目录的 `scripts/check-docs.mjs` 是文档维护脚本：执行 `node scripts/check-docs.mjs`，检查 Git 跟踪和未忽略 Markdown 中本地 Markdown 链接及 HTML 图片/链接的目标文件是否存在，发现缺失则返回失败。它不检查锚点或外部网站可访问性。

`scripts/production/production-preflight.mjs` 检查独立生产配置、私有文件、镜像与可选运行状态；`scripts/production/production-release.sh` 执行维护发布与受约束恢复；`scripts/production/production-edge-check.mjs` 验证入口真实有效配置，`scripts/production/test-production-edge.mjs` 在隔离内部网络中验证本地证书 TLS 与代理行为。测试结束释放临时证书与配置，失败时非空的容器日志保存在报告旁。若进程被强制中断，按终端输出的独立项目名核实 Compose 标签和挂载，清退该项目的容器、网络和报告目录下对应的临时证书目录。依赖更新版 Caddy 的入口和锁文件在 `deploy/edge/`。使用前阅读[生产指南](production.md)，这些脚本不读取或替换本机日常 `.env`，不生成漏洞豁免。

`scripts/collect-container-sources.py` 从已验收 API/Web 镜像读取真实组件版本，收集容器再分发所需的源文件、构建配方和许可。普通 CI 仅输出不可推广的候选元数据；`.github/workflows/promote-reviewed-release.yml` 是固定同仓受审发行清单的手动推广入口，`scripts/promotion_manifest.py` 核对精确主线、对应源码及同一实际候选。分发、失败边界与可见性检查见[容器分发](container-distribution.md)。

## 部署文件如何组合

Windows 宿主机的 `scripts/retain_latest_backup.py` 验证备份后保留最新一份，旧备份交给 `windows_recycle.py` 的回收站专用接口；默认仅预览，显式 `--execute` 才回收。`test_backup_retention.py` 检查无有效恢复点、未知来源及越界保护，运行方法和本机任务依赖见[可靠性说明](reliability.md#windows-本机只保留最新一份)。

| 文件                                                                              | 职责与组合                                                                                              |
| --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `compose.yaml`                                                                    | 日常 API/Web、业务数据卷、备份绑定目录、资源限制和本机入口；首次部署见[README](../README.md)            |
| `frontend/Dockerfile`                                                             | 多阶段构建前端，用 `frontend/nginx/nginx.conf` 托管产物                                                 |
| `backend/Dockerfile`                                                              | API 运行镜像，仅附账号维护脚本、业务域代码和 PDF 解析工具                                               |
| `frontend/nginx/nginx.conf`                                                       | 静态资源、前端路由回退、API 代理与 Web 健康入口                                                         |
| `deploy/compose/compose.acceptance.yaml`                                          | 叠加日常编排用于独立功能/故障验收，隔离镜像标签与备份卷，关闭请求日志和自动备份；可选开启历史命令兼容   |
| `deploy/compose/compose.production-load.yaml`                                     | 叠加日常编排用于保留日志和自动备份的独立负载验收，要求专用备份目录；不与 `compose.acceptance.yaml` 叠加 |
| `deploy/compose/compose.stability.yaml`                                           | 在日常编排与 `compose.production-load.yaml` 后叠加，加入故障供应商及独立备份副本目录                    |
| `deploy/compose/compose.quality.yaml`、`deploy/compose/compose.quality-live.yaml` | 分别在独立功能验收上叠加协议假服务或有持久预算的真实模型代理；真实模式消耗模型额度                      |

`deploy/compose/compose.production.yaml` 是独立生产入口，按[生产配置](production.md)提供自己的配置文件和挂载。`deploy/compose/compose.external-acceptance.yaml` 独立启动 Mailpit 与 S3Mock，供协议集成测试使用。

历史验收报告保留当时路径。复跑当前版本时，将 `deploy/` 下以 `compose.` 开头的场景文件改从 `deploy/compose/` 读取，后端工具按上方脚本索引定位，并使用同版本镜像。默认站点配置为 `frontend/nginx/nginx.conf`，生产编排挂载同目录的 `nginx.production.conf.template` 和 `deploy/edge/Caddyfile`。

覆盖文件仍需显式独立项目名、端口、访问源、镜像标签、数据卷和备份路径；具体命令保留在对应验收报告，不以文件名推断部署安全。`.github/workflows/validation.yml` 执行文档链接、后端、前端、依赖审计及隔离容器验证。

## 本地生成文件与受保护路径

| 路径                                                                                                     | 处理方式                                                                                       |
| -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `.env`、其他实际环境配置                                                                                 | 凭据与运行设置，保留且不提交；演示和生产模板分别为 `.env.example` 和 `.env.production.example` |
| `backend/data/`                                                                                          | 源码运行的 SQLite、WAL 等业务数据，已忽略；不得当作缓存清理                                    |
| `backups/`、自定义 `BACKUP_PATH`/副本目录                                                                | 恢复资产，保留并按备份维护流程管理                                                             |
| Docker 卷 `shopmate-ai_api_data`                                                                         | 日常容器数据库；项目文件整理不删除卷、不执行 `down -v`                                         |
| `frontend/node_modules/`、`backend/node_modules/`                                                        | 可从各自锁文件重新安装的本地依赖，已忽略                                                       |
| `frontend/dist/`、`*.tsbuildinfo`                                                                        | 可重建的构建产物，已忽略                                                                       |
| `backend/.e2e/`                                                                                          | 隔离浏览器测试数据，已忽略，与日常数据库分开                                                   |
| 前后端 `test-results/`、前端 `test-results-container/`、`test-results-operations/`、`playwright-report/` | 自动测试输出，已忽略；有失败需先保留定位证据                                                   |
| `.delivery/`                                                                                             | 本地交付过程材料，已忽略；其中备份、回滚和失败证据需核对后分别处理                             |

发布记录随对应提交保留。清理前核对构建、恢复及追溯依赖。当前工具和验证方法见[文档导航](README.md)。
