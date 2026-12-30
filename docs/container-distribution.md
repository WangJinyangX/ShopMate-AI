# 容器分发与第三方源码

API 和 Web 镜像适用于 Linux/amd64，分别发布到 `ghcr.io/wangjinyangx/shopmate-ai-api` 和 `ghcr.io/wangjinyangx/shopmate-ai-web`。版本使用不可覆盖的 `vX.Y.Z` 标签，部署时可固定到 [对应 Release 列出的 Registry 摘要](https://github.com/WangJinyangX/ShopMate-AI/releases)。生产 Caddy 入口从同版本源码构建。

## 获取和启动

以下示例使用 v0.3.3。先到[发行页](https://github.com/WangJinyangX/ShopMate-AI/releases)确认该版本已正式发布及对应源附件齐全。按 [README](../README.md#快速部署) 获取同标签源码，从标签中的 `.env.example` 初始化 `.env`，设置管理员密码和所需的数据路径。在 `.env` 中按下方示例设置镜像变量。公开镜像无需安装 Node.js/npm、本机构建或 GitHub 登录。

```dotenv
API_IMAGE=ghcr.io/wangjinyangx/shopmate-ai-api:v0.3.3
WEB_IMAGE=ghcr.io/wangjinyangx/shopmate-ai-web:v0.3.3
```

```sh
docker compose pull api web
docker compose up -d --no-build --wait
docker compose ps
```

启动后访问 `http://localhost:18086/api/health`，应返回 `{"status":"ok"}`，再打开商城。日常停止使用 `docker compose stop`，再次启动使用 `docker compose up -d --no-build --wait`。这条入口只需拉取两个镜像，不会执行 Compose 中的 `build` 配置。

主分支可能领先镜像，镜像内容以对应 Release 的提交为准。需要从源码构建时，将两个镜像变量改为 `shopmate-ai-api:local` 和 `shopmate-ai-web:local`，再按 README 执行带 `--build` 的启动命令。其他架构需要自行构建，不能假定已有原生镜像。

镜像仍需要配置、业务卷及上传文件。已有环境升级前准备一致的恢复资料，保留原数据和密钥；不使用 `down -v`。生产入口仍按[生产指南](production.md)独立配置。

## 许可及对应源码

项目原创部分使用 MIT；镜像中第三方部分按各自许可分发。Node.js、Nginx、Alpine 包、Poppler、字体、sharp/libvips 及其依赖保留原许可，不由项目 MIT 重新授权。运行依赖中的 LICENSE/NOTICE 保留在原安装路径，Web 的浏览器依赖、项目及字体许可位于 `/licenses/`，图片署名在 `/images/credits.json`。

每个容器发布版本的 Release 附带 `container-sources-vX.Y.Z.tar.gz` 和 `SHA256SUMS`，提供：

- API/Web 实际层中出现的 Alpine 包名、版本、许可、来源和构建提交，包括后续升级覆盖的记录。每个层的解压摘要均与受测配置逐项核对。自 v0.3.3 起，`manifest.json` 的 `alpineSources[].packages` 按包名和版本列出各子包的许可。逐层 `apk-<层摘要>.json` 的 `P`、`V` 和 `L` 保留原始声明，旧版清单中的单个 `license` 不能代表同一配方的全部子包。另保留官方镜像早期层中 npm/Yarn 的包声明和原有许可，以及从构建阶段复制的三个 PDF 工具的包来源及文件摘要。
- 各 Alpine 包对应提交的 APKBUILD、补丁和安装脚本，以及由官方 `abuild fetch verify` 下载并校验的源文件；包括 GCC Runtime Library Exception 等上游文件。
- 实际 Node.js 版本的源码及完整许可；源码须与 Node 官方同版本校验清单的唯一 SHA-256 条目匹配。历史 npm 工具在实际层中识别到已核实的缺文件版本时，附原上游声明、精确提交和经校验的许可补件；规范许可证与作者原署名分别标明，缺失的上游版权正文不会自行补写。Nginx 对应版本源码及许可。
- 实际 sharp-libvips 版本的上游构建脚本、平台配置、全部组件源码、补丁及第三方通知；组件版本与镜像内 `versions.json` 逐项匹配。
- npm 包声明和原有许可/通知、浏览器构建生成的许可、字体许可和图片署名，以及文件摘要。

下载源码包后先核对外层 SHA-256，再解压并核对包内 `SHA256SUMS`。源码保留原许可、版权及修改说明。Alpine 的重建按对应 APKBUILD 和 `abuild` 流程执行；libvips 按附带的 sharp-libvips `build.sh linuxmusl-x64` 和平台 Dockerfile 执行。源文件已经附带，不依赖本项目作者临时提供。

镜像以聚合方式分发独立程序；Poppler 通过子进程调用，libvips 由 sharp 加载。使用者可以修改、重新构建和替换第三方组件，Dockerfile 与应用源码公开提供；没有添加阻止调试 LGPL 组件或替换共享库的限制。相关义务以源码包中的原许可正文为准。

## 维护发布

候选验证同时保留构建输入，不把最终镜像的扫描零告警替代所有构建阶段。scripts/build_stages.py 从固定提交的干净归档生成一次 Buildx Bake：API 的依赖阶段和最终镜像、Web 的构建阶段和最终镜像、Caddy 的 Go 构建阶段和最终镜像，以及四种实际原始基底。按 linux/amd64 记录源提交、真实配置摘要、有序层和构建图；原 runtime-only 候选重载后的实际配置和层必须与本次构建的产物一致，并复用同一 Edge 镜像进行验收。远端 CI 的 candidate-stage-lineage-reference 仅为身份摘要，不能充当正式候选原报告或批准发布。

本机实际候选须在独占的本项目构建窗口中运行 scripts/scan_stages.py，使用已经核对来源和身份的不可变扫描工具、项目内独用且仍有效的公告库副本。保留原始基底、中间层和最终镜像，以及本轮辅助镜像、复制产物、安装后的 npm 与 Go 组件证据。用同一完整扫描产生 SBOM 并逐项核对；查到告警或无法证明组件身份时不能把缺项记为零。将私有原件保存在本项目 .local，用 scripts/seal_stage_evidence.py 逐一重开和核对，未经独立复核不参与推广；原始扫描/私有记录不上传公开附件。

Edge 的 Go 构建阶段还须核对最终编译后实际缓存导出件字节、模块导入路径与实际物理目录、官方 Go 工具链及两份 vendor 全树（固定原始基础镜像与同次中间阶段逐项一致）；声明哈希、仅链接模块清单或缺少工具链覆盖的扫描不能代替真实原件。

Caddy 的同次构建中间镜像保留由锁文件限定的实际 Go 模块缓存，而不是仅保留最终二进制的链接模块名单。后续编译与本项目测试关闭网络并校验锁文件前后一致；分别核对官方下载记录、物理 ZIP/`.mod`/`.info` 及 H1、实际解析图、编译导出文件摘要、测试结果、链接模块和源许可。只存在历史元数据的坐标不冒称已编译，但原有报告及未知项仍按实保留。实际扫描缺失任何适用组件或许可证据时不能认证为零；这一取证规则并非对新版本已完成验收的声明。

Alpine 源文件优先从官方 `distfiles` 镜像取得，仍由 APKBUILD 的原始摘要校验；镜像缺失时按 `abuild` 原有流程访问上游，任何获取或摘要错误均中止。 sharp-libvips 构建配方中 HarfBuzz 14.5.0 的 GitHub 标签归档与同一官方发布的 `harfbuzz-14.5.0.tar.xz` 是不同的归档字节。此固定版本仅采用已与官方不可变标签树完整验证等价的官方发行归档：核对固定官方 SHA-256、长度、全部 3851 个 Git blob、文件类型、执行位及原许可；清单保留构建配方原 URL、实际官方 URL 与树证明，不伪装为原 tar.gz。其他版本及来源仍按原配方获取。对应源码与许可材料在运行原业务和安全检查的同一台 runner 上，从实际待分发归档及同一组受测镜像收集。公开仓库的普通 CI 只保留 `candidate-distribution-metadata` 和检查计数；不会提供未完成独立再分发审查的对应源码归档或镜像。该回执恒为 `promotionAllowed=false`，不是发布输入，不能据此宣称 CI 镜像已可交付。正式 Release 的对应源附件须覆盖公开镜像的整个可下载期。

构建后的 Docker 保存归档可能还含其他平台描述符或原始构建证明，并不是正式运行归档。CI 只从中选择两个镜像的原始配置和有序层字节，另制运行归档、重新加载，并禁止重新构建或拉取替代镜像，逐栈核对实际运行的 API/Web（含合成提供商）后执行整镜扫描和容器业务回归。转换不会改变运行配置和层内容，但归档、OCI 索引或 Registry manifest 摘要可以不同。运行归档的配置摘要、层顺序、源码提交、构建归档与最终归档的各自摘要记录在 `validated-runtime.json`；对应源码中的 `candidate.json` 与它逐字节相同。该回执不是第三方签名或原始 provenance 文件。

确认目标主线提交上原工程、业务、安全、许可和独立复核均已通过，且独立审查实际待分发的同一候选及完整对应材料。普通 CI 没有发布写权限，只提供不可推广的检查元数据；已移除不再具备合法制品输入的旧发布工作流。由有发布权限的维护者在受控环境，从同一精确主线提交的实际已验收运行归档、对应源归档和身份回执直接交付，不用 CI 元数据充当制品，也不在发布时重新构建另一份镜像。取得并独立验证完整对应材料以前，不创建正式版本 Tag。受控发布须先创建草稿、附好全部经审查的源材料，再将同一 Release 标注为非 Latest 的预发布；匿名核实整包、逐成员摘要及精确候选回执，检查 API/Web 两个版本标签均无冲突后才推送该候选。不部署生产，不更新 GHCR 的 `latest` 标签。

受控维护环境没有现成包写权限时，可由同仓的 `Promote reviewed release` 手动工作流推广已经独立验收的候选。普通 CI 仍只读、只保留三份元数据；发布工作流不下载任何 CI 制品、不接受任意运行编号或 URL。它只接受主线已审查的 `deploy/release/manifests/<version>.json`：清单固定真实源码提交、树、主线 CI 与 CodeQL 聚合结果、两镜像配置和层，以及完整源码、身份回执和运行归档的长度与摘要。先选择真实源码提交 S 并结束候选验收，再单独提交仅增加发布清单的主线 P；版本 Tag 始终绑定 S，不用 P 重新构建。清单不包含凭据或私有记录。

在来源材料已经匿名可取并核验后，才向同一非 Latest 预发布附加临时的 `validated-images-<version>.tar.gz`，保留 `validated-runtime.json` 与 `SHA256SUMS`。工作流只读预检以及有限包写权限的发布阶段均复核同一精确清单；从固定同仓公开 Release 匿名获取、核对源码及运行候选后只加载同一经过审查的镜像（不执行其中程序、不重建），两个版本标记确实不存在才执行推送。未完成审核、权限不足、来源不完整或实际身份不一致时停止。临时运行归档在实际公开拉取、安装、升级和最终验收通过后才可从 Release 清理，对应源码及摘要始终保留。没有真实已审核候选前无需创建发布清单。

新建 GHCR 包可能初始为私有。只有对应源码已经可匿名取得，才可按发布范围公开镜像。用空白客户端匿名拉取两镜像，核对来源、配置与层身份；从新安装完成合成业务验收，并验证原非生产环境的升级和数据一致性。全部通过后，才把同一 Release 更新为正式版并设为 Latest、换上正式版本说明。任何步骤失败都保留对应源和预发布状态，不改写已有镜像、Tag 或既有正式版本；不要把镜像已推送写成验收已完成。

### Internal SMTP acceptance helper

The Mailpit protocol fixture is built from the immutable upstream Mailpit image in
`deploy/compose/mailpit.Dockerfile`, with an explicitly versioned compatible Alpine
package maintenance step. Its upstream image and the maintained fixture are distinct
scan subjects. The maintained fixture retains the original Mailpit executable,
entrypoint, health check, exposed ports and sendmail links. The actual protocol tests
and physical package/scan evidence must use the maintained fixture identity; the
original upstream advisory observations are retained. Neither protocol helper is a
production distribution asset.

For the formal local acceptance window, set `MAILPIT_ACCEPTANCE_IMAGE` to
`shopmate-ai-mailpit-acceptance:<scope>` from the retained actual BuildKit
metadata and physical inspection. Start the isolated protocol project with
`docker compose -p shopmate-external-<scope> -f deploy/compose/compose.external-acceptance.yaml up -d --no-build --pull never`.
Retain the same running container and actual image/configuration/layer identity
before and after the real SMTP/S3 acceptance, zero own containers after cleanup,
and the actual test evidence hash in `protocol-mailpit-runtime.json`. The ordinary
hosted CI helper build is independent and is not a substitute for this local proof.
