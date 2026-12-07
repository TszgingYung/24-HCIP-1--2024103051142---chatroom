"""持久层：只负责 MySQL 读写，不参与实时判定。"""
import os
import threading
import time
import queue
import pymysql
from datetime import datetime

# 加载 .env 中的配置（不引入额外依赖，手动解析 KEY=VALUE）
def _load_env(path='.env'):
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

_load_env()

DB_CONFIG = {
    'host': os.getenv('MYSQL_HOST', 'localhost'),
    'user': os.getenv('MYSQL_USER', 'root'),
    'password': os.getenv('MYSQL_PASSWORD', ''),
    'database': os.getenv('MYSQL_DATABASE', 'chatroom'),
    'charset': 'utf8mb4',
    'autocommit': True,
}

# 归档队列：实时服务层把消息丢进来，后台线程批量落库
archive_queue = queue.Queue()


def get_conn():
    return pymysql.connect(**DB_CONFIG)


def check_mysql():
    """探测 MySQL 是否可用，用于降级判定（不缓存，实时反映服务状态）。"""
    try:
        conn = get_conn()
        conn.close()
        return True
    except Exception:
        return False


def upsert_account(nickname):
    """账号落库：昵称唯一，重复则更新最近登录时间。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO accounts (nickname, last_login_at)
                   VALUES (%s, NOW())
                   ON DUPLICATE KEY UPDATE last_login_at = NOW()""",
                (nickname,),
            )
    finally:
        conn.close()


def write_audit(nickname, action, ip=''):
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                'INSERT INTO audit_log (nickname, action, ip) VALUES (%s, %s, %s)',
                (nickname, action, ip),
            )
    finally:
        conn.close()


def fetch_history(page, page_size=20):
    """按主键游标分页，从 MySQL 读历史，绝不走缓存。"""
    conn = get_conn()
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            offset = (page - 1) * page_size
            cur.execute(
                """SELECT idempotency_key, nickname, content, sent_at
                   FROM messages ORDER BY id DESC LIMIT %s OFFSET %s""",
                (page_size + 1, offset),
            )
            rows = cur.fetchall()
        has_more = len(rows) > page_size
        return rows[:page_size], has_more
    finally:
        conn.close()


def _archive_worker():
    """后台线程：批量、幂等地把 Redis 消息落 MySQL。"""
    while True:
        batch = []
        try:
            batch.append(archive_queue.get(timeout=1))
            while len(batch) < 50:
                batch.append(archive_queue.get_nowait())
        except queue.Empty:
            pass
        if not batch:
            continue
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT IGNORE INTO messages
                       (idempotency_key, nickname, content, sent_at)
                       VALUES (%s, %s, %s, %s)""",
                    batch,
                )
        except Exception as e:
            print('归档失败:', e)
        finally:
            conn.close()
            for _ in batch:
                archive_queue.task_done()


def start_archiver():
    threading.Thread(target=_archive_worker, daemon=True).start()
