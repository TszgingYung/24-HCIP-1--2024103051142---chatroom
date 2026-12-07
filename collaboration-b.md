# 协作说明 - B（hbiev）

- 负责模块：项目一的数据持久层与故障恢复（db.py / sql/init.sql / restore.py）
- 完成情况：三张表建表与索引、消息异步归档、Redis 故障后从 MySQL 全量重建，对账差异 0
- 使用技术：MySQL 8.0 / PyMySQL / Redis
