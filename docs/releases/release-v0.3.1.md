# ShopMate-AI v0.3.1

## 导购与订单

- 本人订单号中的连续数字可能被误认成手机号或证件号码。发送会话历史前先隐藏地址、联系人与邮箱，只为符合格式且经当前顾客归属查询确认的订单号保留原文。工具调用仍独立校验归属。
- 商品推荐在按地区、预算和可售库存校正答复后保留商品关联，刷新会话可读取对应商品。关闭模型时，规则客服以整数分比较小数预算。
- 导购答复在顾客点名的规格旁标出编号，方便核对当前价格和可售件数。评测按编号识别对应条目。
- 客服单独列出各商品分摊优惠后的金额。只有待付款且未申请关单时，才将订单总额标为应付。
- 结算或放弃报价遇到异常成功响应时保留原请求标识，可继续核对执行结果。修复刷新后无法关闭原报价的问题，关闭成功后迟到的请求无法再通过该报价下单。
- 售后状态判断由前后端共用，公开评价和后台筛选统一校验购买行，错配的历史记录不公开。

## 获取与构建

本版已正式发布，从 [v0.3.1 Release](https://github.com/WangJinyangX/ShopMate-AI/releases/tag/v0.3.1) 获取同版本源码、容器对应源码包和 SHA256SUMS。公开 Linux/amd64 镜像为 `ghcr.io/wangjinyangx/shopmate-ai-api:v0.3.1` 与 `ghcr.io/wangjinyangx/shopmate-ai-web:v0.3.1`。生产 HTTPS 入口仍需从同一版本构建。

Web 构建配方移至 `frontend/Dockerfile`，API 仍使用 `backend/Dockerfile`。构建上下文保持仓库根目录。直接调用 Docker 构建 Web 时请使用 `docker build -f frontend/Dockerfile -t shopmate-ai-web:local .`。使用 Compose 无需更改命令。开发测试使用独立数据库，页面审查脚本要求显式设置隔离服务地址。

多场景编排从 `deploy/` 移至 `deploy/compose/`，文件名不变。Nginx 配置归入 `frontend/nginx/`，Caddyfile 归入 `deploy/edge/`。生产运维脚本改在 `scripts/production/` 下调用，自定义生产环境文件及 Alertmanager 配置请使用绝对路径。根目录演示入口、数据卷及配置文件位置不变。

后端验收脚本按 AI、负载与功能验收分别归入 `backend/scripts/ai/`、`backend/scripts/load/` 和 `backend/scripts/acceptance/`。如有自建调度，请按[脚本索引](https://github.com/WangJinyangX/ShopMate-AI/blob/v0.3.1/docs/project-structure.md)更新调用路径。

## 升级与回退

从 v0.3.0 升级不改变业务版本 6 和存储结构版本 1。演示环境按以下顺序操作。

1. 记录现有项目名、镜像摘要、配置和挂载。停写并停止服务，保存完整数据卷、上传目录和配置的匹配副本，验证恢复副本的完整性。不要删除原卷或覆盖原配置。
2. 使用同项目名、原业务卷、原备份策略和对应版本的 Compose 文件。在原配置中仅更新 API_IMAGE、WEB_IMAGE，执行 `docker compose pull api web` 和 `docker compose up -d --no-build --wait`。
3. 检查 `/api/health`、商城页面、账号及历史订单，核对库存与待办，重启并复核。出现差异时先停写，保留现场并核对切换后的交易。回退要恢复匹配的旧配置、镜像及一致数据，避免丢弃新写入。

Windows 的 `retain_latest_backup.py` 仅适用于独立存放的数据库和清单。带图片或副本确认的恢复集需按整组保留，避免在备份或复制期间运行清理。

生产部署另按[发布与恢复指南](https://github.com/WangJinyangX/ShopMate-AI/blob/v0.3.1/docs/production.md)处理维护窗口、外部渠道和恢复集。演示交易与隔离协议测试不证明真实支付、退款、短信或物流可用。
