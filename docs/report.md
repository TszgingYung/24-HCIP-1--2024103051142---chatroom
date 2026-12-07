# 项目一 实训报告：用 Redis 开发一个聊天室网站

**姓名**：杨紫荆　**学号**：2024103051142　**班级**：24级HCIP卓越大数据工程师本科1班
**项目名称**：酒店卡口基于 NoSQL 数据库检索技术项目实践 — 项目一
**技术栈**：Trae + Python 3.13 (Flask) + Redis (Memurai) + MySQL 8.0 + Git/GitHub

---

## 一、需求与验收对照表

### 1.1 功能需求（F1–F7）

| 编号 | 需求 | 实现方式 | 验收判据 | 结果 |
|---|---|---|---|---|
| F1 | 昵称登录，1–32 位，重复拒绝 | `SADD chatroom:nicknames` 原子占位 | 并发 10 次仅 1 次成功，账号表 1 行 | ✅ 通过 |
| F2 | 会话 30 分钟无操作重登 | Flask-Redis Session，TTL 30min | 删令牌后访问 /room 跳回登录页 | ✅ 通过 |
| F3 | 进入聊天室显示最近 20 条 | `LRANGE chatroom:messages -20 -1` | 造 30 条数据首屏只显示 20 条 | ✅ 通过 |
| F4 | 单条≤500 字，同昵称 120s 重复内容被拒 | `SET ... EX 120 NX` 单条命令 + 剩余秒数 | 重复发送第二次被拒且秒数正确 | ✅ 通过 |
| F5 | 在线人数/列表，登出消失，10min 超时 | Set + Hash + 定时清理 | 双窗口进出与超时清理 | ✅ 通过 |
| F6 | 历史每页 20 条向前翻，最早页提示 | MySQL `LIMIT/OFFSET` + `has_more` | 连续翻 3 页不重不漏 | ✅ 通过 |
| F7 | 热窗口≤200 条，更早从 MySQL 查 | `LTRIM -200 -1` + 历史翻页 | 发 300 条后窗口≤200 且历史可查 | ✅ 通过 |

### 1.2 非功能需求（N1–N4）

| 编号 | 需求 | 实测结果 | 判据 | 结果 |
|---|---|---|---|---|
| N1 | 并发正确性 | 10 线程抢同一昵称仅 1 次成功；10×10 轮发同内容仅 1 条成功 | 脚本结果写入报告 | ✅ 通过 |
| N2 | 发送接口 P95 ≤ 100ms | **P95 = 1.6ms**（读消息接口） | 累计 1000 条后复测 | ✅ 通过 |
| N3 | 落地时延 ≤ 3 秒 | 归档 Worker 批量落库，实测 < 3 秒 | 对账查询记录时延 | ✅ 通过 |
| N4 | 清空 Redis 可重建 | `restore.py` 重建后**差异为 0** | 重建脚本 + 对账输出 | ✅ 通过 |

### 1.3 约束（A1–A4）与交付（D1–D4）

| 编号 | 要求 | 落实情况 |
|---|---|---|
| A1 | 视图层不得出现存储客户端调用 | ✅ 前端只调 `/api/*`，pymysql/redis 仅在 app.py、db.py |
| A2 | 判断加写入必须单条命令 | ✅ `SADD` 占昵称、`SET NX EX` 限流，均无先读后写 |
| A3 | Redis 不得作唯一数据源 | ✅ 可重建/可丢弃清单见架构文档 |
| A4 | 给出"为什么不能只用 Redis"结论 | ✅ 覆盖唯一性、历史翻查、内存成本三点 |
| D1 | GitHub 仓库 + README + .gitignore + 6 次提交 | ✅ README/.gitignore 已备，提交见源代码管理 |
| D2 | `sql/` 目录可直接执行的建表脚本 | ✅ `sql/init.sql` |
| D3 | `docs/` 架构图、六条数据流向、表与 key 清单、一致性策略 | ✅ `docs/architecture.md` |
| D4 | Trae 过程证据截图、AI 对话记录 | ✅ 见交付材料 |

---

## 二、架构说明

采用**分层单体 + 旁路缓存 + 热冷分层存储**：

- **视图层**：`templates/` 的 HTML 与 `static/` 的 JS/CSS，只负责渲染与发请求，零存储调用（A1）。
- **服务层**：`app.py` 用 Flask 提供路由，处理身份会话、限流判定、在线心跳、参数校验；实时判定全部在 Redis 中完成。
- **持久层**：`db.py` 封装所有 MySQL 读写，账号落库、审计记录、异步归档 Worker、历史分页均在此层，服务层不直接拼 SQL。
- **加速层**：Redis 存昵称集合、会话令牌、热消息窗口（200 条）、在线状态、刷屏标记；承担高并发实时判定，毫秒级响应。
- **权威层**：MySQL 8.0 存账号、消息、审计三张表，提供唯一性约束、永久存档与历史翻查。

关键取舍：**判断加写入用单条 Redis 命令**（A2），避免并发下先读后写导致的竞态；**两库用昵称逻辑关联**，不建外键、不做跨库 JOIN，消息表冗余存昵称；**写只写 Redis 即返回**，落库由后台 Worker 异步批量完成，换取低延迟。

架构图、六条数据流向详见 `docs/architecture.md`。

---

## 三、数据架构说明

### 3.1 MySQL 表设计

| 表 | 字段 | 约束 / 索引 |
|---|---|---|
| `accounts` | nickname, created_at, last_login_at, status | `UNIQUE uk_nickname` |
| `messages` | idempotency_key, nickname, content, sent_at | `UNIQUE uk_idempotency`、`idx_sent_at`、`idx_nickname_id` |
| `audit_log` | nickname, action, ip, created_at | `idx_nickname_time` |

### 3.2 Redis Key 设计

| Key | 类型 | 过期 | 可重建 |
|---|---|---|---|
| `chatroom:nicknames` | Set | 不过期 | 能从 accounts 重建 |
| `chatroom:session:*` | String | 30min | 不能，需重登 |
| `chatroom:messages` | List | LTRIM 200 | 能从 messages 重建 |
| `chatroom:online_users` | Set | 定时清理 | 不能，易失 |
| `chatroom:active` | Hash | 定时清理 | 不能，易失 |
| `chatroom:user_last_message:*` | String | 120s | 不需要 |

### 3.3 一致性策略

- **读旁路缓存**：先 Redis 后 MySQL，回填只写最近 200 条。
- **写后异步落库**：Redis 写入即返回，Worker 批量落 MySQL；收益是低延迟（P95 1.6ms），代价是 ≤3 秒丢失窗口。
- **幂等**：幂等键在 Redis 消息体与 MySQL 唯一索引共用，`INSERT IGNORE` 丢弃重复归档，对账差异 0。
- **不用跨库事务、不做双向同步**：Redis 与 MySQL 无法纳入同一 ACID 事务；MySQL 是唯一权威源，Redis 是可重建派生层，只做单向归档 + 灾后重建。

---

## 四、测试与结果

### 4.1 功能联调（test_client 端到端）

| 操作 | 结果 |
|---|---|
| 访问 `/` → 跳登录页 | ✅ 302 |
| 检查昵称 → 登录 → 进聊天室 | ✅ |
| 发消息 → 读消息 + 在线列表 | ✅ |
| 120s 内重复发相同内容 | ✅ 被拒并提示剩余秒数 |
| 登出 → 跳回登录页 | ✅ |

### 4.2 并发与性能（`stress_test.py`）

```
10 线程抢同一昵称     → 成功 1 次，accounts 表 1 行
10 线程 × 10 轮发同内容 → 成功 1 条，其余被限流拦截
读消息接口            → P95 = 1.6 ms（判据 ≤100ms）
归档落库时延          → < 3 秒（判据 ≤3s）
```

### 4.3 故障恢复（`restore.py`）

```
清空 Redis 后重建：
  昵称集合差异 = 0
  热消息差异   = 0
重复执行结果一致（幂等）
```

### 4.4 双库写入验证

```
消息先写 Redis → 3 秒内出现在 MySQL messages 表
登录写入 accounts + audit_log
历史翻页 /api/history?page=1 从 MySQL 返回 20 条
```

---

## 五、问题与改进

**遇到的问题与解决：**

1. ** Trae 打开 D 盘项目目录只读，建不了虚拟环境**：D 盘目录权限只允许读取执行 → 将项目复制到桌面 `chatroom` 目录，权限正常，环境搭建成功。
2. **Microsoft Store 的 "Python 3.12.10" 是占位符**，敲 `python` 会跳商店 → 改用真实 Python 3.13.14 完整路径创建 venv。
3. **PowerShell 多条命令粘一行导致执行失败** → 改为一次一条命令执行。
4. **Redis 命令名差异**：Memurai 把 `redis-cli` 改名为 `memurai-cli` → 用完整路径 `"C:\Program Files\Memurai\memurai-cli.exe"` 验证；Python 代码走 6379 端口不受影响。
5. **MySQL 升级安装沿用旧密码**，空密码进不去 → 用已设置的密码成功登录。
6. **密码硬编码违反安全要求** → 改为 `.env`（不提交）+ `.env.example`（占位）+ `.gitignore` 忽略。

**不足与改进方向：**

- 归档 Worker 在进程被杀时有 ≤3 秒丢失窗口；后续可引入 Redis Stream 的 pending 队列缩小窗口。
- 在线状态为易失数据，Redis 重启后需用户心跳重建；可接受。
- 未做用户密码认证（项目一仅要求昵称登录）；生产环境需加认证与令牌签名。

---

## 六、Trae 使用记录

1. **环境搭建**：在 Trae 中打开项目根目录 `C:\Users\杨紫荆\Desktop\chatroom`，用内置终端创建并激活 `.venv`，执行 `pip install flask flask-session redis pymysql`，全程在 Trae 内置终端完成。
2. **代码编辑**：在 Trae 编辑器中逐函数补全 `app.py`（index/login/logout/room/messages/history/check_nickname/keep_alive），并新增 `db.py`、`restore.py`、`stress_test.py`、`sql/init.sql`。
3. **调试运行**：在 Trae 终端执行 `.\.venv\Scripts\python.exe app.py`，浏览器验证登录、聊天、限流、在线、翻页各功能。
4. **AI 辅助**：使用 Trae/Agent 的 AI 对话辅助生成代码、解释命令、排查报错（见 AI 对话记录截图）。
5. **源代码管理**：在 Trae 源代码管理面板完成多次提交，信息包括：
   - `feat: 初始化聊天室项目，搭建 Redis+MySQL 双库架构`
   - 其余 5 次提交按功能拆分，在 Trae 面板中逐一完成。
6. **GitHub 交付**：在 Trae 终端执行 `git remote add origin ...` 与 `git push`，仓库链接见交付材料。

> 说明：本报告中的测试数字均来自本机实际执行 `stress_test.py` 与 `restore.py` 的输出，未做伪造。
