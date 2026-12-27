# 真实认证与部署验证

验证日期：2026-10-17（Asia/Shanghai）。本次将纯前端测试身份改为真实服务端账号与会话；支付、物流、退款和客服仍是业务模拟。

本页保留认证首版的实现及验证记录，后续增加了昵称维护、用户改密与员工权限。现行操作见[账号维护](development.md#账号维护)，接口权限及仓储范围见 [API 说明](api.md)和[多仓库存与履约](warehouses.md)。早期验证见[角色验收](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/acceptance/role-acceptance-20261020.md)和[传统电商归档](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/archive/traditional-commerce.md)。

## 实现范围

当前管理权限要求显式 `staff_access` 记录。首次创建管理员时与账号同事务写入店主权限；启动升级只对历史 UUID 管理员执行一次补录，既有 `staff-*` 员工不会自动升级。迁移标记写入后，权限记录缺失、无效或已停用均拒绝管理登录和会话，未映射的管理操作默认拒绝。缺失记录应由店主排查或执行明确维护，重启不会自动修复权限。

接口只接受普通 JSON 请求体，压缩请求返回415及 `UNSUPPORTED_CONTENT_ENCODING`；前端发送方式不变。

- 新增 Node.js / Express 后端，使用 Node 24 内置 SQLite。账号、会话、限流状态和业务数据持久化；业务操作在 SQLite 事务内提交，失败回滚。
- 用户可注册、自动登录、退出并重新登录。账号按小写唯一；昵称、账号格式和密码长度均在服务端校验。注册接口严格拒绝角色、用户 ID 等额外字段。
- 密码使用独立随机盐与 scrypt（N=131072、r=8、p=1、64 字节输出），使用定时安全比较。数据库不保存明文密码；不存在账号也执行密码派生，登录错误统一为「账号或密码错误」。
- 会话使用 32 字节随机令牌，数据库仅保存 SHA-256 摘要；Cookie 设置 HttpOnly、SameSite=Strict，支持 HTTPS Secure。用户与管理员 Cookie 独立，8 小时绝对有效期，登录替换当前角色旧令牌，退出即时撤销。
- 管理员仅通过环境变量首次初始化；不存在默认通用密码。提供管理员密码更新命令，更新后撤销该管理员的全部会话。
- 所有写入接口均要求自定义请求头和允许的 Origin，不开放 CORS。登录按来源连接限流，并按角色/账号限制尝试；注册同样限流，计数保存在 SQLite。
- 商品、库存、订单、售后和客服服务移到后端。接口固定所需角色，身份来自有效 Cookie，业务逻辑校验数据归属；响应只包含当前用户私有数据，管理数据仅返回给有效管理员。
- 前端路由每次进入时向服务端核验，后台轮询同步状态；会话失效后清理展示状态并回到登录页。网络请求有 10 秒超时，服务异常显示连接错误，不回退到演示身份。

旧 localStorage 业务数据和 sessionStorage 演示身份均不导入服务端，浏览器内容不能作为真实身份或业务事实。日常数据库保留初始商品，初始没有普通用户、订单和收货地址；固定 `lin` / `chen` 只存在于隔离测试夹具。

## 接口与持久化

| 接口                            | 行为                                                 |
| ------------------------------- | ---------------------------------------------------- |
| `POST /api/auth/register`       | 注册普通用户并签发用户会话                           |
| `POST /api/auth/login`          | 按角色校验账号与密码，签发独立会话                   |
| `POST /api/auth/profile`        | 更新本人昵称并同步账号/业务资料                      |
| `POST /api/auth/password`       | 校验原密码、更新哈希并撤销该用户全部会话             |
| `POST /api/auth/logout`         | 撤销指定角色当前会话并清除 Cookie                    |
| `GET /api/bootstrap?role=user`  | 返回公共目录初始化和当前用户身份、有限私有上下文     |
| `GET /api/bootstrap?role=admin` | 按有效员工身份初始化管理上下文；业务列表另用分页接口 |
| `GET /api/state`                | 固定 410，旧全量接口已退出                           |
| `POST /api/actions/:method`     | 允许列表、角色校验、参数校验、归属校验后执行操作     |
| `GET /api/health`               | API 与 SQLite 连接健康检查                           |

首版数据库包括 `accounts`、`sessions`、`rate_limits` 和 `state`。当前业务数据已迁移到分领域 `biz_*` 表及关系投影，原 `state` 只保留迁移证据；SQLite `BEGIN IMMEDIATE` 保证业务写入的事务边界，详见[当前存储规则](reliability.md#存储和并发规则)。运行形态仍为单实例。

Docker 后端仅开放内部 3001 端口，Nginx 对外监听本机 18086。数据卷为 `shopmate-ai_api_data`，挂载 `/app/data`；不得误删日常数据卷。前端构建不包含管理员密码，`.env` 和本地测试数据均被 Git 与 Docker 构建上下文忽略。

首版验证范围和当时的故障记录见[认证首版验证记录](https://github.com/WangJinyangX/ShopMate-AI/blob/707e993f9357ade78fb2fa9a0aeca1080a502a0f/docs/authentication.md#认证首版验证记录)。

## 当前扩展与首版边界

独立生产模式已经增加邮箱／短信验证、找回密码、管理 TOTP MFA、恢复码、会话撤销、资料导出及注销，入口和配置见[账号与通知](integrations.md#邮件短信与账号验证)。默认 HTTP 演示配置仅供本机，生产配置由 HTTPS Caddy 入口和仅信任该入口的 Nginx 代理组成；已有普通演示编排不承担公网真实 IP 信任配置。

演示数据恢复仅在演示模式且显式开放时可用，会重置所有用户的业务数据并保留账号；生产模式拒绝该操作。管理员密码和 MFA 离线维护命令仅在可访问部署环境、满足对应停机要求的终端执行。

实现参考：[Node.js crypto](https://nodejs.org/docs/latest-v24.x/api/crypto.html)、[Node.js SQLite](https://nodejs.org/docs/latest-v24.x/api/sqlite.html)、[OWASP 会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

![用户登录](screenshots/login-desktop.png)

![管理登录](screenshots/admin-login-desktop.png)

![手机注册](screenshots/register-mobile.png)
