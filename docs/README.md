# 文档导航

第一次运行从[项目 README](../README.md)开始；了解代码组织先读[项目结构与阅读顺序](project-structure.md)。日常配置和维护以本目录的当前说明为入口，历史报告只说明记录时的实现与验收结果。

## 当前使用与维护说明

预构建 API/Web 镜像、许可源码材料和升级入口见[容器分发说明](container-distribution.md)。

[v0.4.0 变更、升级与回退](releases/release-v0.4.0.md) · [正式发行记录](https://github.com/WangJinyangX/ShopMate-AI/releases)

| 文档                                       | 适用问题                                                       |
| ------------------------------------------ | -------------------------------------------------------------- |
| [项目结构与阅读顺序](project-structure.md) | 目录职责、前后端源码入口、脚本用途、部署覆盖配置与本地文件边界 |
| [架构与运行边界](architecture.md)          | 请求数据流、事务与异步处理、身份存储及单机部署取舍             |
| [HTTP 接口总览](api.md)                    | 按调用方定位身份、商城命令、支付、物流与内部监控接口           |
| [多仓库存与履约](warehouses.md)            | 仓库授权、调拨、包裹发货、退货质检和迁移                       |
| [开发与运维](development.md)               | 本地启动、配置、账号维护、按改动范围选择验证命令               |
| [单店生产部署与恢复](production.md)        | Linux 独立生产配置、HTTPS、镜像发布、监控及停机恢复            |
| [生产外部服务接入](integrations.md)        | 支付、退款对账、账号验证、物流、通知、S3、图片和备份接入       |
| [认证说明](authentication.md)              | 账号、会话、接口和认证边界                                     |
| [AI 客服与知识库](ai-support.md)           | 模型配置、知识上传发布、检索、用户确认操作与失败恢复           |
| [AI 质量验证](ai-quality.md)               | 回归、真实模型对照、RAG 指标、盲审、调用预算与费用汇总         |
| [存储、稳定性与故障处理](reliability.md)   | 存储规则、在线备份、升级迁移、离线恢复与排障                   |
| [运行观测与备份副本](monitoring.md)        | 宿主机监控、告警、维护静默、备份副本及其恢复边界               |
| [商品示意图与素材许可](assets.md)          | 素材来源、许可、署名与替换要求                                 |

## 验收报告与证据

当前验证方法见[开发与运维](development.md)、[隔离负载与数据核对](load-testing.md)和 [AI 质量验证](ai-quality.md)。对照版本时区分合成回归、真实模型尝试和独立评分。

[单仓经营规则（v4）](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/commerce-v4.md)和旧版证据按固定提交查阅，保留当时文件与引用关系。查看[历次版本说明](https://github.com/WangJinyangX/ShopMate-AI/tree/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/releases)、[专项验收](https://github.com/WangJinyangX/ShopMate-AI/tree/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance)、[原始结果](https://github.com/WangJinyangX/ShopMate-AI/tree/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/qa)、[设计与交付记录](https://github.com/WangJinyangX/ShopMate-AI/tree/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/archive)和[早期截图](https://github.com/WangJinyangX/ShopMate-AI/tree/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/screenshots)。历史命令与文件布局只适用于对应提交。
