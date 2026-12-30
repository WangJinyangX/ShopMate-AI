# ShopMate-AI

ShopMate-AI 是面向单商家的中文多仓商城。顾客可以问“100 元以内有哪些桌面收纳用品”，核对规格和实时可售库存，再确认加购。订单跨仓拆分后，顾客能逐包签收、按商品退款。商家在同一后台管理商品、库存、发货、退货和客服知识库。

[快速部署](#快速部署) · [智能导购](#智能导购与-ai-agent) · [交易与多仓履约](#交易与多仓履约) · [运行架构](#运行架构) · [文档导航](docs/README.md)

![ShopMate-AI 智能导购与商品分类](docs/screenshots/v030-storefront.jpg)

默认演示环境使用模拟交易，无需模型密钥即可使用商品搜索、FAQ 和人工客服。生产模式的支付、物流及账号验证需要单独配置并验收。

[v0.4.0 技术升级说明](docs/releases/release-v0.4.0.md) · [正式发行与对应源码](https://github.com/WangJinyangX/ShopMate-AI/releases) · [API 镜像](https://github.com/WangJinyangX/ShopMate-AI/pkgs/container/shopmate-ai-api) · [Web 镜像](https://github.com/WangJinyangX/ShopMate-AI/pkgs/container/shopmate-ai-web)

开发者可从[开发指引](AGENTS.md)和[项目结构](docs/project-structure.md)进入。源码构建仍在仓库根执行，Compose 分别使用 [API](backend/Dockerfile) 和 [Web](frontend/Dockerfile) 的镜像配方。已有部署请先阅读[本次升级与回退说明](docs/releases/release-v0.4.0.md#升级与回退)。

## 智能导购与 AI Agent

**100 元以内，桌面收纳怎么选？** 在 [H02 选购任务](backend/scripts/ai/ai-quality-holdout.mjs#L26) 中，购物伙伴查到一款带提手的编织收纳篮。小号 69 元、可售 27 件，大号 79 元、可售 28 件。两个规格相差 10 元。顾客可以继续追问尺寸，选好规格和数量后再确认加购。

**普通款和定制款都能换货吗？** 另一道 [H18 政策问答](backend/scripts/ai/ai-quality-holdout.mjs#L206) 要求同时给出期限和例外。回答引用了 [星桥换货政策](backend/scripts/ai/ai-quality-cases.mjs#L16) 的两段原文。

> 星桥普通款需在收到商品后的7天内申请换货。
>
> 星桥定制款不支持普通换货；仅质量问题可联系人工处理。

这两例取自 [v0.3.2 的真实模型验收](docs/ai-quality.md#v032-发布后独立-ai-质量复核)，商品和政策均为合成数据，星桥规则只适用于该示例。实际结算会按收货地重新核对可售库存。下单后可查看各包裹进度，并按商品申请售后。下方实拍另展示商品对比和加购确认。

![购物伙伴对比商品规格与价格](docs/screenshots/v030-guide.jpg)

| 顾客的下一步                   | 购物伙伴和商城如何处理                                                                                                                                        |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 追问商品或订单                 | 结合会话上下文调用商品工具或查询登录顾客本人的订单。服务端根据查询结果展示价格、库存和物流状态。                                                              |
| 咨询配送或退换政策             | 对已发布文档使用 SQLite FTS5 关键词检索与向量检索，可选模型重排。重排期间撤回或换版的资料不再引用，只从同次融合结果补足；新答复的引用注明模型重排或融合排序。 |
| 加购、取消待付款订单或申请售后 | 顾客先核对确认卡片。确认时服务端重新校验权限和业务状态，重复确认不会重复执行。                                                                                |
| 遇到服务故障                   | 向量检索失败时使用关键词结果，重排失败时保留融合顺序。对话生成失败时保留消息，顾客可重试或转人工。                                                            |

![加购前核对商品、数量与可售库存](docs/screenshots/v030-confirm.jpg)

以上客服截图来自隔离环境，使用合成数据和模拟模型回复。启用真实模型前请阅读[模型配置与外部数据处理范围](docs/ai-support.md#模型配置)。

## 交易与多仓履约

顾客在商品页试算运费，结算时查看预计分包。商城按配送范围分仓预占库存，顾客一次付款后按包裹确认收货。售后可按商品和数量申请，涉及多个退货仓时分别寄回、收货和质检。详见[多仓库存与履约](docs/warehouses.md)。

经营概览汇总订单、售后与客服待办。仓库人员可从低库存提醒定位仓库和规格，核对预占、待发和调拨锁定。

![经营概览与运营待办](docs/screenshots/v030-dashboard.jpg)

![多仓履约与库存核对](docs/screenshots/v030-warehouse.jpg)

客服人员可以维护 FAQ，上传政策文档，经人工核对并发布后供客服检索。

![客服知识库与文档发布](docs/screenshots/v030-knowledge.jpg)

后台截图使用合成交易数据，热销榜中的测试商品借用了演示图片。截图来源和商品图片许可见[素材说明](docs/assets.md#版本运行截图)。

## 运行架构

```mermaid
flowchart LR
  Browser["顾客 / 运营浏览器"] --> Web["Web：Nginx + Vue 3 / TypeScript"]
  Web --> API["单 API：Express 5 / Node.js 24"]
  API --> DB[("SQLite + 本地文件")]
  API -. "可选 AI 客服与知识索引" .-> AI["模型 / Embedding / Reranker API"]
  API -. "生产模式另行配置并验收" .-> Providers["支付 / 通知 / 物流 / 对象存储"]
```

默认 demo 只需 API 和 Web 两个服务；SQLite 随 API 运行，不需要额外的数据库或 Redis。单写入节点的边界、事务和后台任务见[架构说明](docs/architecture.md)。外部服务虚线表示可选接入，未配置模型时仍能使用商城、FAQ 和人工客服。

## 快速部署

| 使用方式         | 需要准备                               | 入口                                         |
| ---------------- | -------------------------------------- | -------------------------------------------- |
| 直接体验正式版本 | Git、Docker、Compose；Linux/amd64 镜像 | [公开 Packages 启动](#3-启动服务)，无需编译  |
| 修改后自建镜像   | 同上；访问基础镜像与 npm 源            | [源码 Docker 构建](#从源码构建)              |
| 热更新与调试     | Node.js 24、npm；PDF 功能另需 Poppler  | [宿主源码开发](docs/development.md#本地开发) |

### 1. 前置条件

准备 Git、已启动的 Docker 和支持 `--wait` 的 Docker Compose。预构建镜像适用于 Linux/amd64，已在 Windows Docker Desktop 的 Linux 容器模式和 Linux/amd64 CI 环境验证。ARM64（含 Apple Silicon）没有已发布的原生镜像。源码构建的验收范围同样是 Linux/amd64。演示交易无需模型密钥。

### 2. 获取项目与配置

下方命令适用于 v0.4.0；若正式发行页尚未发布该版本，请使用已有正式发行版本和相同标签。先在[正式发行页](https://github.com/WangJinyangX/ShopMate-AI/releases/latest)确认版本，源码和两个 Linux/amd64 镜像须使用同一正式标签。

```sh
git clone --branch v0.4.0 https://github.com/WangJinyangX/ShopMate-AI.git
cd ShopMate-AI
```

使用同一标签的 Compose 配置和镜像。已有环境升级前请保留原配置和业务卷，并按[生产指南](docs/production.md#备份与失败恢复)准备可验证的恢复资料。镜像摘要与对应源码附件以正式 Release 为准。

在项目根目录复制配置模板。Windows PowerShell：

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Linux 或 macOS：

```sh
[ -f .env ] || cp .env.example .env
```

打开 `.env`，填写 `ADMIN_PASSWORD`，使用 10–128 位、至少包含字母和数字的密码。首次启动会创建管理员，用户名默认为 `admin`。已有部署请使用[密码维护命令](docs/development.md#账号维护)修改密码。

### 3. 启动服务

Linux 首次部署先创建备份目录，供容器内的用户（UID/GID 均为 1000）写入。自定义了 `BACKUP_PATH` 时，请将下列路径换成实际目录，并确保父目录已存在。

```sh
if [ ! -e ./backups ]; then
  mkdir -m 0700 -- ./backups
  sudo chown 1000:1000 -- ./backups
fi
ls -ldn -- ./backups
```

已有目录先核对用途和权限，仅按需调整目录本身。Windows Docker Desktop 通常可直接启动。首次备份的可写性和恢复校验见[可靠性与运维](docs/reliability.md#正常运行和观测)。

**使用公开镜像**。在 `.env` 中取消以下两行的注释。公开拉取无需 GitHub 登录。

```dotenv
API_IMAGE=ghcr.io/wangjinyangx/shopmate-ai-api:v0.4.0
WEB_IMAGE=ghcr.io/wangjinyangx/shopmate-ai-web:v0.4.0
```

```sh
docker compose pull api web
docker compose up -d --no-build --wait
docker compose ps
```

#### 从源码构建

需要从克隆的源码运行时，将 `.env` 的 `API_IMAGE` 和 `WEB_IMAGE` 分别设为 `shopmate-ai-api:local`、`shopmate-ai-web:local`。构建需要访问基础镜像仓库和 npm 源。

```sh
docker compose up -d --build --wait
docker compose ps
```

### 4. 访问

当 `api` 和 `web` 均显示 `healthy`，打开[健康接口](http://localhost:18086/api/health)，应看到 `{"status":"ok"}`。随后即可进入[商城](http://localhost:18086/)或[管理后台](http://localhost:18086/admin/login)。默认仅供本机访问，体验时统一使用 `localhost`。

### 5. 第一次体验

新商城已包含商品、分类和 FAQ。用第一笔订单体验顾客和运营人员如何配合。

1. 在商城[注册顾客账号](http://localhost:18086/register)。库存和价格筛选会显示符合条件的商品规格。选好规格和数量后，可在商品页选省份试算运费，进入结算后按实际地址与优惠重新报价。
2. 完成模拟支付并记下订单号。另开标签页，用刚配置的管理员账号登录后台。在“订单管理”找到订单，填入模拟承运商和单号后发货。运营首页可查看待发货、售后审核和人工接待的超时情况。
3. 回到商城核对物流并确认收货。若售后需要寄回商品或人工客服需要补充信息，可从置顶的待处理通知进入对应申请或会话。

### 6. 常见问题

- **启动失败。** 使用 `docker compose logs --tail 100 api web` 查看日志。镜像和配置排查见[开发与运维](docs/development.md)。
- **端口 18086 已占用。** 按[端口配置](docs/development.md#切换端口)同时修改 `APP_PORT` 和 `APP_ORIGINS`，访问时使用新端口。
- **停止或再次启动。** 使用 `docker compose stop` 停止服务；已有容器可使用 `docker compose start --wait` 直接启动。首次安装或切换镜像版本时使用 `docker compose up -d --no-build --wait`。业务数据在 Docker 卷中，`docker compose down -v` 会删除该卷。版本升级和镜像摘要见[容器分发说明](docs/container-distribution.md)。

## 测试与质量验证

合成协议回归覆盖 40 项，独立任务覆盖 18 题。模型选型另查四道关键题的三次表现和逐题退步。历史 v0.3.3 等价候选的 18/18 项真实模型任务由独立 AI 评为 98/108，未取得人工评分；v0.3.3 最终分发候选复用了有据的等价性验收，未重复调用。详见 [v0.3.3 质量复核](docs/ai-quality.md#v033-独立-ai-质量复核)，历史版本首轮 H10 降级和定向复测仍见[历史质量复核](docs/ai-quality.md#v032-发布后独立-ai-质量复核)。各版本实际交付结果及限制见[正式发行记录](https://github.com/WangJinyangX/ShopMate-AI/releases)。

## 生产版与外部接入

生产目标为 Linux Docker Compose、单店、单 API、SQLite。支持的供应商适配代码已包含在仓库中；后续在已实现的产品范围内填写配置、挂载凭据并完成平台开通及联调。真实账号、商户审核、公网回调和云资源需要自行准备。

| 能力                 | 已实现范围                                                        | 接入入口                                              |
| -------------------- | ----------------------------------------------------------------- | ----------------------------------------------------- |
| 支付、退款与渠道对账 | 微信 Native/H5，支付宝电脑网站/WAP；查单关单、异步退款、差异复核  | [支付配置](docs/integrations.md#微信支付)             |
| 账号与安全           | 邮箱或手机验证、找回密码、会话撤销、管理 TOTP MFA、资料导出及注销 | [账号与通知](docs/integrations.md#邮件短信与账号验证) |
| 物流                 | 真实运单录入、快递100订阅回调、查询和退货轨迹                     | [物流接入](docs/integrations.md#快递100)              |
| 图片与恢复           | 本地/S3 存储、显式迁移、快照与图片恢复集、远端上传下载校验        | [存储与备份](docs/integrations.md#图片存储与远端备份) |
| 经营与运维           | 商家和协议管理、HTTPS、只读监控、告警配置、维护发布与恢复         | [生产部署](docs/production.md)                        |

本地协议与功能验证已完成，真实平台接入按[验收清单](docs/integrations.md#本地验证与实网验收)进行。后台“接入状态”展示配置和运行数据。生产环境使用独立的 `.env.production` 和生产 Compose。

生产用 Caddy 入口随当前版本源码提供。依赖修复、构建与镜像扫描见 [HTTPS 入口安全说明](docs/security/production-edge-security.md)。

微信 H5 支付链接遵循官方五分钟有效期；到期后先查单，再按原支付单号恢复链接，跳转前重新确认状态，详见[H5 链接刷新与限制](docs/integrations.md#h5-支付链接刷新)。

## 从哪里读源码

```text
frontend/    Vue 商城与运营后台、Nginx 站点配置、浏览器测试
backend/     Express API、SQLite 事务、后台任务与后端测试
shared/      前后端共用的类型、API 契约和测试辅助代码
deploy/      HTTPS 入口、生产和验收编排、监控模板
scripts/     仓库检查与宿主机维护脚本
docs/        开发说明、业务规则、验收报告和历史证据
.github/     GitHub Actions 验证流程
```

追踪下单流程，可从[结算页面](frontend/src/views/shop/CheckoutView.vue)进入[前端 API 调用](frontend/src/services/api.ts)，再看[后端 HTTP 入口](backend/src/app.ts)和[订单事务](backend/src/commerce.ts)。其他模块和脚本见[项目结构与阅读顺序](docs/project-structure.md)。

请求和数据流见[架构与运行边界](docs/architecture.md)，调用入口见[HTTP 接口总览](docs/api.md)。本地开发和测试见[开发指南](docs/development.md#本地开发)，生产发布从[上线核对](docs/production.md#上线核对)开始。

业务规则、AI 知识库、压测条件、故障记录及历史发布统一从[文档导航](docs/README.md)查阅。参与开发前阅读[贡献说明](CONTRIBUTING.md)；安全问题通过[GitHub 私密报告](SECURITY.md)提交。

## 许可证

原创代码和文档以 [MIT](LICENSE) 发布。第三方依赖、字体和照片保留各自许可，详见[第三方说明](THIRD_PARTY_NOTICES.md)与[图片署名](docs/assets.md)。正式版本、升级说明与已知限制见 [Releases](https://github.com/WangJinyangX/ShopMate-AI/releases)。
