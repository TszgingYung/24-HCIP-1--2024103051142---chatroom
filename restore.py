"""故障恢复脚本：Redis 被清空后，从 MySQL 重建昵称集合与最近 200 条消息。

用法：
    python restore.py          # 重建并对账
    python restore.py --wipe   # 先清空 Redis 热数据，再重建（演示用）
"""
import sys
import json
import redis
import db

r = redis.Redis(host='localhost', port=6379, db=0)

NICKNAME_SET_KEY = 'chatroom:nicknames'
MESSAGES_KEY = 'chatroom:messages'


def rebuild(wipe=False):
    if wipe:
        r.delete(NICKNAME_SET_KEY, MESSAGES_KEY)
        print('已清空 Redis 热数据（昵称集合 + 热消息窗口）')

    conn = db.get_conn()
    try:
        with conn.cursor() as cur:
            # 1. 从账号表全量重建昵称集合（不过期）
            # 以 MySQL 为权威：先清空再写入，避免残留 Redis 中不存在的昵称导致对账差异
            cur.execute('SELECT nickname FROM accounts WHERE status = 1')
            nicknames = [row[0] for row in cur.fetchall()]
            r.delete(NICKNAME_SET_KEY)
            if nicknames:
                r.sadd(NICKNAME_SET_KEY, *nicknames)

            # 2. 从消息表最近 200 条重建热窗口
            cur.execute(
                """SELECT idempotency_key, nickname, content, sent_at
                   FROM messages ORDER BY id DESC LIMIT 200"""
            )
            rows = cur.fetchall()
            hot = []
            for mid, nickname, content, sent_at in rows:
                hot.append(json.dumps({
                    'id': mid,
                    'nickname': nickname,
                    'message': content,
                    'time': sent_at.strftime('%H:%M:%S'),
                }, ensure_ascii=False))
            # 数据库是倒序取的最新 200 条，反转后 LPUSH 保证列表内时间正序
            if hot:
                r.delete(MESSAGES_KEY)
                r.rpush(MESSAGES_KEY, *reversed(hot))
    finally:
        conn.close()
    return len(nicknames), len(hot)


def verify():
    """对账：Redis 与 MySQL 的差异必须为 0。"""
    conn = db.get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT nickname FROM accounts WHERE status = 1')
            db_nicks = {row[0] for row in cur.fetchall()}
            cur.execute(
                """SELECT idempotency_key, nickname, content
                   FROM messages ORDER BY id DESC LIMIT 200"""
            )
            db_msgs = {(r[0], r[1], r[2]) for r in cur.fetchall()}
    finally:
        conn.close()

    redis_nicks = {x.decode('utf-8') for x in r.smembers(NICKNAME_SET_KEY)}
    redis_msgs = set()
    for raw in r.lrange(MESSAGES_KEY, 0, -1):
        m = json.loads(raw.decode('utf-8'))
        redis_msgs.add((m['id'], m['nickname'], m['message']))

    nick_diff = len(db_nicks ^ redis_nicks)
    msg_diff = len(db_msgs ^ redis_msgs)
    print(f' nickname 差异: {nick_diff}  (MySQL {len(db_nicks)} / Redis {len(redis_nicks)})')
    print(f' 热消息差异:   {msg_diff}  (MySQL {len(db_msgs)} / Redis {len(redis_msgs)})')
    return nick_diff + msg_diff


if __name__ == '__main__':
    wipe = '--wipe' in sys.argv
    print('=== Redis 故障恢复 ===')
    n_nick, n_msg = rebuild(wipe=wipe)
    print(f'重建完成：昵称 {n_nick} 个，热消息 {n_msg} 条')
    print('=== 对账结果 ===')
    total = verify()
    print(f'总差异: {total} -> ' + ('通过 ✅' if total == 0 else '不通过 ❌'))
