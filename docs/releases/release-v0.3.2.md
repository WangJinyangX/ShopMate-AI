# ShopMate-AI v0.3.2

## 依赖维护

- 后端运行依赖采用 npm 官方兼容版本，更新支付适配器的间接 HTTP 依赖锁；前端更新间接开发工具依赖锁，并移除不再使用的间接锁项。两份 `package.json`、业务代码、支付契约、业务与存储版本和原安全检查要求不变。API/Web 构建阶段增加独立 BuildKit npm 内容缓存，默认仍执行联网原锁安装；显式优先缓存仅用于已验摘要的内容，不改变正式安全门禁。镜像验收先检查实际层、历史包、从构建阶段复制的 PDF 工具以及对应源码，正式交付前仍须独立审查同一实际候选；普通 CI 仅提供不可推广的元数据，不持有发布写权限；已移除没有受控候选输入的旧发布工作流。最终运行归档重新加载后再做整镜扫描和容器业务回归，原始扫描及构建证明不作为公开附件。
- 本次交付验证须覆盖原完整应用检查、安全检查、对应源码、合成交易及已有环境升级。实际验证结论、镜像摘要与对应源码以正式 Release 中列出的对应提交、主线 CI 和实际制品验收回执为准。

## 获取与构建

确认 [GitHub Releases](https://github.com/WangJinyangX/ShopMate-AI/releases) 中 v0.3.2 已结束预发布并标为正式版后，下载同版本源码、容器对应源码包和 SHA256SUMS。公开 Linux/amd64 镜像为 `ghcr.io/wangjinyangx/shopmate-ai-api:v0.3.2` 与 `ghcr.io/wangjinyangx/shopmate-ai-web:v0.3.2`。发布之前，请沿用 [v0.3.1 正式版本](https://github.com/WangJinyangX/ShopMate-AI/releases/tag/v0.3.1)及其原始说明，不提前使用未公开标签。生产 HTTPS 入口仍需从同一版本构建。

## 升级与回退

从 v0.3.1 升级不改变业务版本 6 和存储结构版本 1。保持原项目名、业务卷、备份策略及私有配置；停写并停止现有服务，保存并独立验证一致恢复资料，再更新 API_IMAGE、WEB_IMAGE 到同一正式发布版本和摘要。使用对应版本的 Compose 启动入口 `docker compose pull api web` 和 `docker compose up -d --no-build --wait`。

复核健康、商城、账号与历史订单数据，确认启动和重启无异常。出现异常时停止进一步写入，按匹配旧镜像、配置及一致数据的方式恢复，不盲目覆盖原业务卷。详情见[生产部署与恢复指南](https://github.com/WangJinyangX/ShopMate-AI/blob/v0.3.2/docs/production.md)。隔离合成交易不等于真实支付、退款、物流或外部通知已经验收。
