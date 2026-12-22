# ShopMate-AI 开发指引

本项目是单商家、多仓履约的中文商城。保持单 API 与 SQLite 单写入节点。先读[贡献说明](CONTRIBUTING.md)、[架构](docs/architecture.md)和[模块索引](docs/project-structure.md)。

## 代码与契约

- 从 `frontend/src/router.ts` 定位页面，`stores/` 管理会话，`services/` 负责请求、快照与未知结果恢复。API 与类型以 `shared/domain/` 为准，调用双方和测试同步更新。
- 从 `backend/src/index.ts` 追踪启动、任务和退出，从 `app.ts`、`read-routes.ts` 和 `production/routes.ts` 追踪 HTTP。写操作在领域事务内复核身份、库存和版本，保留请求幂等与错误契约。外部网络调用放在写事务之外。存储升级使用增量迁移，验证旧库及恢复。
- `backend/src/ai/` 的工具只使用当前顾客可见的事实。发给供应商前脱敏。加购、取消或售后提案须由顾客确认，执行时重新校验。分别记录合成回归、真实模型、检索和降级结果。
- 默认编排为根目录 `compose.yaml`。其他场景位于 `deploy/compose/`，Caddy 配置和构建位于 `deploy/edge/`，Web 站点配置位于 `frontend/nginx/`。生产与隔离验收场景见[部署组合](docs/project-structure.md#部署文件如何组合)。默认 demo 模拟交易，与真实商户配置隔离。

## 验证

Node.js 24 下从仓库根分别执行 `npm --prefix backend ci`、`npm --prefix frontend ci`。两个工作区均执行 `npm --prefix <工作区> run typecheck` 和 `npm --prefix <工作区> test`。前端另跑 `lint`、`format:check` 和 `build`，文档执行 `node scripts/check-docs.mjs`。工具前提、浏览器、PDF 与隔离协议服务见[验证命令](docs/development.md#验证命令)。

浏览器夹具会重置测试库。先核实 `PLAYWRIGHT_DATABASE_PATH` 与 `PLAYWRIGHT_BASE_URL`，只指向隔离测试目标。使用合成账号与模拟渠道，禁止提交运行配置、数据库、备份或密钥。发布前核对[容器分发](docs/container-distribution.md)和[升级与恢复](docs/production.md)。安全问题按[安全政策](SECURITY.md)私下报告。
