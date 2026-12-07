"""并发验证脚本：10 线程 × 10 轮，验证昵称唯一性与限流准确性。

用法：python stress_test.py
"""
import concurrent.futures
import time
import db
import app as m

BASE = 'http://127.0.0.1:5000'


def try_login(session_id):
    """每个线程用同一个昵称登录，只有 1 次应成功。"""
    c = m.app.test_client()
    r = c.post('/login', data={'nickname': '并发测试同一昵称'})
    return r.get_json().get('success', False)


def try_send(i):
    """同一昵称快速发送相同内容，只有第 1 条应成功。"""
    c = m.app.test_client()
    with c.session_transaction() as sess:
        sess['nickname'] = '限流测试用户'
    r = c.post('/api/messages', json={'message': '重复内容测试'})
    return r.get_json().get('success', False)


def run():
    # 清理测试脏数据
    conn = db.get_conn()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM accounts WHERE nickname = '并发测试同一昵称'")
        cur.execute("DELETE FROM messages WHERE nickname = '限流测试用户'")
    conn.close()
    m.redis_client.srem(m.NICKNAME_SET_KEY, '并发测试同一昵称')

    print('=== 测试 1：并发 10 线程登录同一昵称 ===')
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(try_login, range(10)))
    success_count = sum(results)
    conn = db.get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM accounts WHERE nickname = '并发测试同一昵称'")
        db_rows = cur.fetchone()[0]
    conn.close()
    print(f' 登录成功次数: {success_count} / 10 （期望 1）')
    print(f' 账号表行数:   {db_rows} （期望 1）')
    login_ok = (success_count == 1 and db_rows == 1)

    print('=== 测试 2：10 线程 × 10 轮 发送相同内容 ===')
    m.redis_client.delete(m.USER_LAST_MESSAGE_KEY + '限流测试用户')
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        all_results = []
        for _ in range(10):
            batch = list(ex.map(try_send, range(10)))
            all_results.extend(batch)
    send_success = sum(all_results)
    print(f' 发送成功次数: {send_success} / 100 （期望 1，其余被 120 秒限流拦截）')
    limit_ok = (send_success == 1)

    print('=== 测试 3：发送接口响应时间 P95 ===')
    c = m.app.test_client()
    with c.session_transaction() as sess:
        sess['nickname'] = '性能用户'
    times = []
    for i in range(100):
        c.post('/api/messages', json={'message': f'性能测试 {i}'})
        t0 = time.perf_counter()
        c.get('/api/messages')
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    p95 = times[int(len(times) * 0.95)]
    print(f' P95 = {p95:.1f} ms （要求 < 100 ms）')
    perf_ok = p95 < 100

    print('=== 汇总 ===')
    print(f' 昵称唯一性: {"通过 ✅" if login_ok else "不通过 ❌"}')
    print(f' 限流准确性: {"通过 ✅" if limit_ok else "不通过 ❌"}')
    print(f' 响应时间:   {"通过 ✅" if perf_ok else "不通过 ❌"}')


if __name__ == '__main__':
    run()
