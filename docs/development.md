# 开发与运维

首次 Docker 部署见 [README](../README.md)。本页用于开发、排查和维护，命令以 PowerShell 为例。

开始阅读源码前，先看 [项目结构与脚本索引](project-structure.md)；其他资料见 [文档导航](README.md)。

## 配置与访问

根目录 `.env` 从 `.env.example` 复制，已有配置应保留。`ADMIN_PASSWORD` 必须设置，不能上传凭据。首次启动初始化管理员，后续重启不会覆盖已有账号或密码。

直接运行正式镜像时，按 [README 的 Packages 入口](../README.md#快速部署) 在 `.env` 设置 `API_IMAGE`、`WEB_IMAGE`，执行 `docker compose pull api web` 和 `docker compose up -d --no-build --wait`，不需要本机编译。以下镜像源和 `build` 参数只用于源码构建；构建前将这两个镜像变量设回 `shopmate-ai-api:local`、`shopmate-ai-web:local`。

标准 Dockerfile 支持构建参数 `ALPINE_MIRROR`，默认使用 Alpine 官方 CDN。本机遇到该 CDN 的 APK 索引 I/O 错误时，可在 `.env` 显式设置 `ALPINE_MIRROR=https://mirrors.aliyun.com/alpine`，再执行正常构建；该站列于 [Alpine 官方镜像列表](https://mirrors.alpinelinux.org/)。参数只替换源地址前缀，保留基础镜像对应发行版路径、包签名校验及安全更新，不自动切源或无限重试。独立构建生产 HTTPS 入口时，使用 `docker build --build-arg ALPINE_MIRROR=https://mirrors.aliyun.com/alpine -f deploy/edge/Dockerfile -t shopmate-ai-edge:local .`。CI 未配置该参数时仍使用默认 CDN。

若已定位 `npm ci` 的某个依赖下载持续 `ECONNRESET`，先核对具体 tarball URL、HTTPS 可达性和原锁文件的 integrity。两份 Dockerfile 另提供仅构建期的 `NPM_REGISTRY`，默认 `https://registry.npmjs.org`，可显式运行 `docker compose build --build-arg NPM_REGISTRY=https://registry.npmmirror.com`。它沿用 [npm 的 registry 覆盖规则](https://docs.npmjs.com/cli/v11/using-npm/config/#replace-registry-host)，不改写锁文件的版本、resolved 或 integrity，也不关闭 TLS 校验；锁文件原有非默认 registry URL 仍按 npm 规则处理。不要通过删除锁文件、关闭校验或无限重试掩盖下载问题。正常构建与 CI 不设置该参数时继续使用默认配置。

API 与 Web 的构建阶段分别使用项目专属 BuildKit npm 内容缓存；缓存不复制进运行镜像。默认仍联网执行原 `npm ci` 且按锁校验内容。已确认缓存仅含当前锁中逐包 integrity 校验过的可信 tarball 时，可以显式运行 `docker compose build --build-arg NPM_PREFER_OFFLINE=true` 优先读取缓存；缺件仍从声明来源获取。不复制其他项目缓存、索引、日志、配置或凭据，不改变锁文件、npm 审计与整镜安全门禁。CI 不传此参数时保持默认行为。

宿主机 `.npmrc` 的 registry 不会自动传入 Docker 构建。需要持续使用已验证的镜像源时，将以下 `build.args` 合入本机 `compose.override.yaml` 的对应服务，保留已有的环境和备份设置。该本机文件不提交 Git；随后正常执行 `docker compose build` 即可使用此配置。

```yaml
services:
  api:
    build:
      args:
        NPM_REGISTRY: https://registry.npmmirror.com
  web:
    build:
      args:
        NPM_REGISTRY: https://registry.npmmirror.com
```

| 配置                               | 用途                                                                          |
| ---------------------------------- | ----------------------------------------------------------------------------- |
| `APP_PORT`                         | Docker 对外端口，默认 18086                                                   |
| `API_IMAGE`、`WEB_IMAGE`           | API/Web 镜像引用；未设置时使用本机 `:local`，公开 Packages 可按版本或摘要固定 |
| `ADMIN_USERNAME`、`ADMIN_PASSWORD` | 首次管理员初始化及密码维护命令使用                                            |
| `APP_ORIGINS`                      | 允许写入请求的访问源，多个地址用逗号分隔；更换端口时同步修改                  |
| `COOKIE_SECURE`                    | HTTPS 部署时设为 `true`，同时配置实际访问源                                   |
| `BACKUP_PATH`                      | 主机备份目录，默认 `./backups`，独立于业务卷                                  |
| `LOG_REQUESTS`                     | 默认记录脱敏请求 ID、路径、状态和耗时，容器日志轮转                           |

Docker 默认只监听 `127.0.0.1`，后端没有主机映射端口。修改 `APP_ORIGINS` 不会自动开放外部监听，公开部署还需配置入口、HTTPS 和访问控制。`localhost` 与 `127.0.0.1` 的 Cookie 独立，体验双端时统一使用一种地址。

```powershell
docker compose ps
docker compose logs --tail 100 api web
docker compose stop
docker compose up -d --no-build --wait
```

静态服务健康检查为 `/healthz`，API 与数据库健康检查为 `/api/health`。

### 切换端口

例如 18086 已被占用时，在根目录 `.env` 中同时修改以下两项，保留原管理员配置：

```dotenv
APP_PORT=18090
APP_ORIGINS=http://localhost:18090,http://127.0.0.1:18090
```

执行 `docker compose up -d --wait` 应用配置，随后统一通过 `http://localhost:18090` 访问商城与管理端。端口使用其他值时，两个访问源也要同步替换；只改对外端口可能导致页面能打开但写入请求被来源校验拒绝。

## 账号维护

用户在商城注册，可在个人中心修改昵称和密码；改密需要验证原密码，并撤销该用户的全部会话。管理员不开放公开注册，用户和管理员使用独立 Cookie。

更换管理员密码：编辑根目录 `.env` 中的 `ADMIN_PASSWORD`，然后执行以下命令。只改配置或重建容器不会更新已有密码；命令成功后撤销该管理员全部旧会话。

```powershell
docker compose run --rm --no-deps api node --import tsx scripts/admin-password.ts
```

认证与权限细节见 [认证说明](authentication.md)。

## 本地开发

使用 Node.js 24，依赖版本以前后端 `package-lock.json` 为准。配置根目录 `.env`，在 `APP_ORIGINS` 中加入实际 Vite 访问源，例如 `http://127.0.0.1:5173`。分别在仓库根目录的两个终端运行：

```powershell
npm --prefix backend ci
npm --prefix backend run dev
```

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1
```

后端默认监听 `127.0.0.1:3001`，Vite 使用 5173 并代理 `/api/`。后端启动脚本读取根目录 `.env`；本地数据在 `backend/data/shopmate.sqlite`，与 Docker 数据卷独立。

本地处理 PDF 还需要 Poppler 的 `pdfinfo`、`pdftotext`、`pdftoppm` 位于启动后端进程的 `PATH` 中；安装后重新打开终端，用以下命令检查。Debian／Ubuntu 可安装 `poppler-utils`，macOS 可通过 Homebrew 安装 `poppler`，Windows 使用适用于本机的 Poppler 二进制包并将其工具目录加入 `PATH`。Docker API 镜像已包含 `pdfinfo`、`pdftotext`、`pdftoppm`，无需在宿主机额外安装。

```powershell
pdfinfo -v
pdftotext -v
pdftoppm -v
```

PDF 文字提取在本地执行，扫描页和图片识别仍需模型 API，文档索引需 Embedding；配置及边界见 [AI 客服与知识库](ai-support.md)。

## 验证命令

按改动范围选择必要检查，已通过且代码未变时不重复扩大测试。以下为各类检查入口，不要求每次全部执行：

仅修改文档或移动文件时，在仓库根目录运行 `node scripts/check-docs.mjs` 检查本地链接；该检查也会在 CI 中执行。

```powershell
npm --prefix backend run typecheck
npm --prefix backend test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run format:check
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:e2e
```

首次使用格式检查前，安装前端开发依赖，并在 Python 3.13 环境中运行 `python -m pip install -r scripts/requirements-format.txt`。在仓库根目录运行 `npm --prefix frontend run format:check` 检查自有源码、当前文档和配置；追加 `-- --write` 可按相同范围修正格式。Prettier 处理 Web 源码、JSON、YAML、HTML、SVG 和 Markdown，Black 处理 Python；Dockerfile、Nginx 和工具控制文件检查行尾空白及文件末尾换行。Windows 工作副本的 CRLF 在比较时按 LF 处理。

本地范围包含未暂存和未忽略的新文件，不包含被忽略的本机 `compose.override.yaml`。CI 使用 `--tracked`，只验证版本库中的文件。历史报告、测试样例、运行数据、第三方素材文件和凭据不参与格式化，排除项见[格式排除清单](../.prettierignore)。

CI 的默认浏览器回归保留一次诊断重试，出现先失败再成功的用例时仍会报告失败。独立 HTTPS 套件不重试。容器源码收集只在下载 GitHub PR 补丁时使用工作流的只读令牌，以免共享运行器耗尽匿名配额。

完整依赖审计使用 `npm --prefix backend audit` 和 `npm --prefix frontend audit`，包含开发依赖。当前 CI 对所有严重级别设门禁，并对实际 API、Web 和生产 HTTPS 入口镜像执行全严重级别扫描。CodeQL `security-and-quality` 覆盖 JavaScript/TypeScript、Python 和 Actions。生产入口的依赖修复见 [HTTPS 入口安全说明](security/production-edge-security.md)。

容器系统包和 Node.js 内置组件不属于项目 npm 锁文件的审计范围。更新 Dockerfile 中的官方基础镜像摘要后，应重新构建并扫描实际镜像；运行时安全公告还需核对对应 Node.js 补丁版本，不能只比较其内置库显示的版本号，因为安全修复可能回移植而不改库版本号。

```powershell
docker compose build --pull
docker scout cves local://shopmate-ai-api:local
docker scout cves local://shopmate-ai-web:local
```

CI 使用 Trivy 扫描 API、Web 和生产 HTTPS 入口镜像中的系统包及应用库，完整报告仅在本次 runner 上用于判定；公开的 `container-scan-counts` 只列出三种镜像的报告是否可用及各级数量，不包含逐项发现。每次运行的 `acceptance-counts` 只包含各合成阶段的实际状态、可获得的计数、源码提交和已准备候选的摘要；未运行或缺报告不会记为通过。Playwright 保留 expected / unexpected / flaky / skipped，AI 区分通过、失败与未运行，不公开问题、回答、账户、日志或浏览器追踪。当前镜像门禁覆盖所有严重级别，包括尚无修复版本的条目。npm 审计用于项目的 npm 依赖，镜像验收以实际扫描结果为准。

普通 CI 在同一 runner 上完成全部候选和对应源码验证后，只导出 `candidate-distribution-metadata`：提交、有序镜像层与配置摘要、归档摘要、校验后的源包成员数。它恒为 `promotionAllowed=false`，不包含可加载镜像或源码内容，也不能用于发布。根据[容器分发说明](container-distribution.md)取得正式公开镜像，或者保留独立核验过的本地候选并在 Docker 中加载；不能以元数据替代二进制和对应源码的实际审查。已有业务数据卷保持不变。

**运行浏览器测试前先核对目标。** 默认不设置 `PLAYWRIGHT_BASE_URL` 和 `PLAYWRIGHT_DATABASE_PATH`，Playwright 会启动隔离后端和 Vite，使用 `backend/.e2e/shopmate.sqlite`。运行前释放 3001/5173 端口。Windows 默认使用已安装的 Edge。Linux 需在 `frontend` 目录先执行 `npx playwright install --with-deps chromium`。

- 设置 `PLAYWRIGHT_DATABASE_PATH` 会覆盖本地测试库路径。[测试夹具](../frontend/e2e/fixtures.ts)会清空账号、会话等数据并重建测试数据，只能指定可丢弃的测试库。
- 设置 `PLAYWRIGHT_BASE_URL` 后，[Playwright 配置](../frontend/playwright.config.ts)跳过自动启动，直接访问指定服务。确认目标是隔离环境后再运行，禁止指向日常或生产实例。

外部容器写入验收必须使用独立项目、镜像标签、端口和数据卷，不能指向日常部署。使用[应用验证工作流](../.github/workflows/validation.yml)中容器认证与交易、运营、维护和角色验收各步骤的启动参数与测试命令。日常环境只做健康与公开目录等只读检查。

AI 改动在隔离容器运行 40 条协议契约和 18 条独立任务的合成回归。需要比较真实模型或复盘 API 日志用量时，使用 [AI 质量验证](ai-quality.md) 中的真实批次和汇总命令。

## 数据保存与升级

Compose 项目名为 `shopmate-ai`，SQLite 文件位于 API 容器 `/app/data/shopmate.sqlite`，挂载卷为 `shopmate-ai_api_data`。不要执行 `docker compose down -v`。备份应使用 SQLite 在线备份机制，或停服后备份完整数据；不能只复制运行中的主文件而忽略 WAL。

当前业务版本为 6，存储版本为 1，启动时自动迁移。5→6 的库存转换见[多仓库存与履约](warehouses.md)，升级及回退使用匹配的镜像与一致恢复集。维护停机、备份和恢复命令见 [可靠性与运维](reliability.md)。业务存储分为领域记录表及 SKU、订单行关系表，历史快照保留 JSON 字段，旧 `state` 只读保留为迁移证据。运行架构为单 API、SQLite 单写入节点。

网页“恢复演示数据”默认关闭，不用于日常排查。需要恢复数据时执行停写、备份、离线恢复与核验流程，不能删除数据卷重来。

## 源码与详细记录

目录职责、源码入口和脚本用途统一维护在 [项目结构](project-structure.md)；当前业务、验收证据与历史交付记录统一从 [文档导航](README.md) 查找。
