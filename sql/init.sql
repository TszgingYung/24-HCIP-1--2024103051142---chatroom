-- ============================================
-- 项目一：Redis 聊天室 - MySQL 建库建表脚本
-- 权威持久层：账号、历史消息、登录审计
-- ============================================

CREATE DATABASE IF NOT EXISTS chatroom
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_unicode_ci;

USE chatroom;

-- 1. 账号表：昵称唯一性的最终裁决
CREATE TABLE IF NOT EXISTS accounts (
    id            BIGINT AUTO_INCREMENT PRIMARY KEY,
    nickname      VARCHAR(32)  NOT NULL,
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_login_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status        TINYINT      NOT NULL DEFAULT 1 COMMENT '1=正常 0=禁用',
    UNIQUE KEY uk_nickname (nickname)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='账号表';

-- 2. 消息表：历史消息归档，幂等键与 Redis 消息体共用
CREATE TABLE IF NOT EXISTS messages (
    id          BIGINT AUTO_INCREMENT PRIMARY KEY,
    idempotency_key VARCHAR(64) NOT NULL COMMENT '幂等键，与Redis消息体共用',
    nickname    VARCHAR(32)  NOT NULL,
    content     VARCHAR(500) NOT NULL,
    sent_at     DATETIME(3)  NOT NULL,
    UNIQUE KEY uk_idempotency (idempotency_key),
    KEY idx_sent_at (sent_at),
    KEY idx_nickname_id (nickname, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='历史消息表';

-- 3. 审计表：登录/登出动作记录
CREATE TABLE IF NOT EXISTS audit_log (
    id         BIGINT AUTO_INCREMENT PRIMARY KEY,
    nickname   VARCHAR(32)  NOT NULL,
    action     VARCHAR(16)  NOT NULL COMMENT 'login / logout',
    ip         VARCHAR(64)  NOT NULL DEFAULT '',
    created_at DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    KEY idx_nickname_time (nickname, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='登录审计表';
