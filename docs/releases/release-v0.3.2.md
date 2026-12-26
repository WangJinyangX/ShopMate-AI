# ShopMate-AI v0.3.2

## 依赖维护

- 后端运行依赖采用 npm 官方兼容版本，更新支付适配器的间接 HTTP 依赖锁；前端更新间接开发工具依赖锁，并移除不再使用的间接锁项。两份 `package.json`、业务代码、支付契约、业务与存储版本和原安全检查要求不变。API/Web 构建阶段增加独立 BuildKit npm 内容缓存，默认仍执行联网原锁安装；显式优先缓存仅用于已验摘要的内容，不改变正式安全门禁。镜像验收先检查实际层、历史包、从构建阶段复制的 PDF 工具以及对应源码，正式交付前仍须独立审查同一实际候选；普通 CI 仅提供不可推广的元数据，不持有发布写权限；已移除没有受控候选输入的旧发布工作流。最终运行归档重新加载后再做整镜扫描和容器业务回归，原始扫描及构建证明不作为公开附件。
- 本次交付验证须覆盖原完整应用检查、安全检查、对应源码、合成交易及已有环境升级。实际验证结论、镜像摘要与对应源码以正式 Release 中列出的对应提交、主线 CI 和实际制品验收回执为准。

## 实际交付验收

- 源版本提交 [1e68ebe](https://github.com/WangJinyangX/ShopMate-AI/commit/1e68ebe0a6879ca457180946ab8bea6f8f72f686) 的 [Application](https://github.com/WangJinyangX/ShopMate-AI/actions/runs/51603782112) 与 [CodeQL](https://github.com/WangJinyangX/ShopMate-AI/actions/runs/51603782106) 通过。应用 CI 实际 175 项浏览器回归通过（1 项原有跳过，无失败或偶发）、合成协议契约 40/40、独立任务 18/18、边缘检查 8/8，API、Web 及边缘镜像的全等级扫描计数均为零。后续受控审批主线 [Application](https://github.com/WangJinyangX/ShopMate-AI/actions/runs/51615066579) 与 [CodeQL](https://github.com/WangJinyangX/ShopMate-AI/actions/runs/51615066620) 均通过；恢复记录手动读取测试的竞态已在 [#16](https://github.com/WangJinyangX/ShopMate-AI/pull/16) 修复，不改变生产业务。
- 本地实际重新生成并审查两个运行候选，逐项核对对应源码、运行层及分发范围。公开对应源码包 500 个有摘要记录的成员、完整校验文件和运行归档均实际从 Release 匿名下载并通过验证。[受控发布工作流](https://github.com/WangJinyangX/ShopMate-AI/actions/runs/51715394695) 再次完成源与运行制品校验，按不覆盖既有标签的门禁成功发布两个标签。公开镜像实际匿名拉取，17 个 API 层、13 个 Web 层的有序解压摘要均符合评审清单。
- 全新匿名取得同一版本源码并从空卷按照 README 运行两项已公开的同版本镜像，两服务健康，商城及后台页面可访问；隔离模拟业务七项分别通过，覆盖账号、目录、用券购买、故障恢复、分批退款、履约、评价及再次购买。
- 等价候选的真实模型验收共尝试 19 次。首轮 18 项中一次上游请求失败并降级，随后定向复测 H10 一次，共获得 18 份完整答复。合成协议与独立任务的自动断言另计。本次在内容等价、当前候选安全扫描、合成回归及独立冷启动验证通过后复用既有证据，没有再次调用付费模型。发布后的[独立 AI 质量复核](../ai-quality.md#v032-发布后独立-ai-质量复核)另行对完成的 18 份答复评分；人工质量评分仍待完成，不据此宣称开放问答全面正确。
- [#20](https://github.com/WangJinyangX/ShopMate-AI/pull/20) 合入主线后，评测工具增加了四类报告的结构校验。正式 API 镜像内的脚本仍对应 v0.3.2，使用新校验请从包含该 PR 的源码运行。
- 先前隔离实际旧库恢复核对 82 表，81 项业务表一致，只有正常周期任务的调度时间前移；本机当前旧库指纹与已验原库一致，保留原业务卷和配置完成升级。升级后 82 表完整性检查及外键检查通过，81 项业务表一致；两次默认 `docker compose start --wait` 后业务表、队列稳定字段与整个 SQLite 文件摘要均一致，均恢复到原停止状态。
- 已知限制：维护者明确接受的一项中风险告警（#46）仍保留，未静默关闭；镜像全等级扫描计数零不表示所有应用安全风险都已消除。未在真实支付、退款、通知、物流渠道中执行生产副作用，也没有 ARM64 原生镜像验收。公开版本正式状态以 Release 标记为准。

## 获取与构建

[v0.3.2 Release](https://github.com/WangJinyangX/ShopMate-AI/releases/tag/v0.3.2) 已正式发布并标为 Latest。可下载对应版本源码、容器对应源码包及 SHA256SUMS。公开 Linux/amd64 镜像为 `ghcr.io/wangjinyangx/shopmate-ai-api:v0.3.2` 与 `ghcr.io/wangjinyangx/shopmate-ai-web:v0.3.2`。生产 HTTPS 入口仍需从同一版本构建。

## 升级与回退

从 v0.3.1 升级不改变业务版本 6 和存储结构版本 1。保持原项目名、业务卷、备份策略及私有配置；停写并停止现有服务，保存并独立验证一致恢复资料，再更新 API_IMAGE、WEB_IMAGE 到同一正式发布版本和摘要。使用对应版本的 Compose 启动入口 `docker compose pull api web` 和 `docker compose up -d --no-build --wait`。

复核健康、商城、账号与历史订单数据，确认启动和重启无异常。出现异常时停止进一步写入，按匹配旧镜像、配置及一致数据的方式恢复，不盲目覆盖原业务卷。详情见[生产部署与恢复指南](https://github.com/WangJinyangX/ShopMate-AI/blob/v0.3.2/docs/production.md)。隔离合成交易不等于真实支付、退款、物流或外部通知已经验收。
