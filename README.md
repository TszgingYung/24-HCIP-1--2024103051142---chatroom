# 聊天室网站（项目一：Redis + MySQL 双库）

用 Redis 开发、MySQL 兜底的内部聊天室，50 人以内。输入昵称即可进入，显示最近消息与在线人数，同一昵称 120 秒内不能重复发送相同内容，历史消息可翻页，服务重启后历史不丢。

## 采用的架构

分层单体 + 旁路缓存（Cache-Aside）+ 热冷分层存储：

- **视图层**：`templates/` 与 `static/`，只调 API，不直接连接任何数据库。
- **实时服务层**：`app.py`，负责昵称原子占位、会话、在线状态、刷屏判定、热消息窗口（Redis List）。
- **持久服务层**：`db.py`，负责账号落库、消息归档、审计、历史分页（MySQL）。
- **Redis 热区**：昵称集合、会话令牌、最近 200 条消息、在线集合、活跃时间、刷屏标记。
- **MySQL 冷区**：账号表、消息表、审计表。

Redis 是可从 MySQL 重建的加速层，MySQL 是不可替代的持久层。

## 运行步骤

1. 安装依赖：`pip install -r requirements.txt`（或使用已建好的 `.venv`）
2. 配置数据库：复制 `.env.example` 为 `.env`，填写 MySQL 密码
3. 建库建表：`mysql -u root -p < sql/init.sql`
4. 启动 Redis（Memurai 服务自动运行）
5. 启动服务：`python app.py`，浏览器打开 `http://127.0.0.1:5000`

## 验收对照表

| 编号 | 需求 | 实现位置 |
|---|---|---|
| F1 | 昵称登录去重 | `app.py` login() — `SADD` 原子占位 |
| F2 | 30 分钟会话 | `app.config['PERMANENT_SESSION_LIFETIME']` |
| F3 | 最近消息展示 | `handle_messages()` — Redis List 尾 20 条 |
| F4 | 发送与限流 | `handle_messages()` — 带 TTL 的占位键 |
| F5 | 在线用户 | 在线集合 + 活跃时间哈希 + 超时清理 |
| F6 | 历史翻页 | `/api/history` + 前端按钮 — MySQL 分页 |
| F7 | 容量控制 | `LTRIM` 保持热窗口不超过 200 条 |
| N1 | 并发正确性 | `stress_test.py` |
| N2 | 响应时间 | `stress_test.py` — P95 |
| N4 | 可恢复性 | `restore.py` — 重建并对账差异为 0 |

## Trae 使用说明

全部代码在 Trae 中编写，虚拟环境、依赖安装、运行调试、Git 提交均在 Trae 内置终端完成。AI 对话与报错分析过程已截图留存于报告。
