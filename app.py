from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_session import Session
import redis
import time
import uuid
import json
import os
from datetime import datetime, timedelta
import db

app = Flask(__name__)
# 会话签名密钥从环境变量读取（存在 .env，不提交到仓库），避免硬编码泄露
app.secret_key = os.getenv('FLASK_SECRET_KEY', 'dev-only-secret-change-me')

# 配置Redis
app.config['SESSION_TYPE'] = 'redis'
app.config['SESSION_REDIS'] = redis.Redis(host='localhost', port=6379, db=0)
app.config['SESSION_PERMANENT'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=30) #30 分钟无操作需重新登录
app.config['SESSION_COOKIE_NAME'] = 'chatroom_session'

# 确保 .env 中的变量已加载（db 模块导入时已加载，这里重新读取密钥）
db._load_env()
app.secret_key = os.getenv('FLASK_SECRET_KEY', app.secret_key)

Session(app)

# 连接到Redis
redis_client = redis.Redis(host='localhost', port=6379, db=0)

# 键名常量
ONLINE_USERS_KEY = 'chatroom:online_users'
MESSAGES_KEY = 'chatroom:messages'
NICKNAME_SET_KEY = 'chatroom:nicknames'
USER_LAST_MESSAGE_KEY = 'chatroom:user_last_message:'
ACTIVE_KEY = 'chatroom:active'

# 限流脚本：把"判断重复 + 写入占位 + 设 120s 过期"合并为一条 Lua，在 Redis 内原子执行。
# 满足 A2：判断加写入必须是单条命令，杜绝并发下"先读后写"的竞态。
RATE_LIMIT_LUA = """
local last = redis.call('GET', KEYS[1])
if last == ARGV[1] then
    return redis.call('TTL', KEYS[1])
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return 0
"""
rate_limit = redis_client.register_script(RATE_LIMIT_LUA)


@app.route('/')
def index():
    """重定向到登录页面"""
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    """登录页面"""
    if request.method == 'GET':
        return render_template('login.html')
    nickname = (request.form.get('nickname') or '').strip()
    if not (1 <= len(nickname) <= 32):
        return jsonify({'success': False, 'message': '昵称需为 1-32 个字符'})
    if not redis_client.sadd(NICKNAME_SET_KEY, nickname):
        return jsonify({'success': False, 'message': '昵称已被占用'})
    session['nickname'] = nickname
    session.permanent = True
    redis_client.hset(ACTIVE_KEY, nickname, time.time())
    # 降级放行：MySQL 不可用时仍允许登录（实时判定全在 Redis），账号/审计异步补写
    try:
        db.upsert_account(nickname)
        db.write_audit(nickname, 'login', request.remote_addr)
    except Exception as e:
        print('[降级] MySQL 不可用，登录放行，账号/审计待补写:', e)
        session['degraded'] = True
    return jsonify({'success': True, 'redirect': url_for('room'),
                    'degraded': bool(session.get('degraded'))})


@app.route('/logout')
def logout():
    """注销用户"""
    nickname = session.pop('nickname', None)
    if nickname:
        redis_client.srem(ONLINE_USERS_KEY, nickname)
        redis_client.hdel(ACTIVE_KEY, nickname)
        db.write_audit(nickname, 'logout', request.remote_addr)
    session.clear()
    return redirect(url_for('login'))


@app.route('/room')
def room():
    """聊天室页面"""
    nickname = session.get('nickname')
    if not nickname:
        return redirect(url_for('login'))
    redis_client.sadd(ONLINE_USERS_KEY, nickname)
    redis_client.hset(ACTIVE_KEY, nickname, time.time())
    return render_template('room.html', nickname=nickname)


@app.route('/api/messages', methods=['GET', 'POST'])
def handle_messages():
    """处理消息的API"""
    nickname = session.get('nickname')
    if not nickname:
        return jsonify({'error': '未登录'}), 401

    if request.method == 'POST':
        data = request.get_json()
        content = (data.get('message') or '').strip()
        if not content:
            return jsonify({'success': False, 'message': '消息不能为空'})
        if len(content) > 500:
            return jsonify({'success': False, 'message': '消息不能超过500字'})
        last_key = USER_LAST_MESSAGE_KEY + nickname
        # 单条 Lua 原子完成"判重 + 占位 + 设 TTL"，返回 >0 表示重复并带剩余秒数
        ttl = int(rate_limit(keys=[last_key], args=[content, 120]))
        if ttl > 0:
            return jsonify({'success': False, 'message': f'两分钟内不能发送重复消息，请等待 {ttl} 秒'})
        sent_at = datetime.now()
        msg_id = str(uuid.uuid4())
        msg = json.dumps({
            'id': msg_id,
            'nickname': nickname,
            'message': content,
            'time': sent_at.strftime('%H:%M:%S'),
            'sent_at': sent_at.strftime('%Y-%m-%d %H:%M:%S.%f'),
        }, ensure_ascii=False)
        pipe = redis_client.pipeline()
        pipe.rpush(MESSAGES_KEY, msg)
        pipe.ltrim(MESSAGES_KEY, -200, -1)
        pipe.execute()
        # 占位已由上面的 Lua 脚本在限流判定时原子写入，此处不再重复 SETEX
        # 写后异步落库：幂等键 msg_id 在 Redis 消息体与 MySQL 唯一索引中共用
        db.archive_queue.put((
            msg_id, nickname, content,
            sent_at.strftime('%Y-%m-%d %H:%M:%S.%f'),
        ))
        return jsonify({'success': True})

    clear_offline()
    raw = redis_client.lrange(MESSAGES_KEY, -20, -1)
    messages = [json.loads(m.decode('utf-8')) for m in raw]
    online = [u.decode('utf-8') for u in redis_client.smembers(ONLINE_USERS_KEY)]
    return jsonify({'messages': messages, 'online_users': online})


def clear_offline():
    """清理10分钟无活动的在线用户"""
    now = time.time()
    for u in redis_client.smembers(ONLINE_USERS_KEY):
        name = u.decode('utf-8')
        last = redis_client.hget(ACTIVE_KEY, name)
        if not last or now - float(last) > 600:
            redis_client.srem(ONLINE_USERS_KEY, name)


@app.route('/api/history')
def history():
    """历史翻页：只查 MySQL，不走缓存。"""
    if not session.get('nickname'):
        return jsonify({'error': '未登录'}), 401
    try:
        page = max(1, int(request.args.get('page', 1)))
    except ValueError:
        page = 1
    try:
        rows, has_more = db.fetch_history(page)
    except Exception as e:
        # MySQL 不可用时历史翻页降级：明确提示，不让页面 500
        print('[降级] MySQL 不可用，历史翻页暂停:', e)
        return jsonify({'messages': [], 'has_more': False, 'page': page,
                        'degraded': True,
                        'message': '数据库暂不可用，历史消息稍后可查'}), 503
    return jsonify({
        'messages': [{
            'nickname': r['nickname'],
            'message': r['content'],
            'time': r['sent_at'].strftime('%H:%M:%S'),
        } for r in rows],
        'has_more': has_more,
        'page': page,
    })


@app.route('/api/health')
def health():
    """健康检查：实时返回 Redis 与 MySQL 的可用状态，供前端降级提示。"""
    try:
        redis_client.ping()
        redis_ok = True
    except Exception:
        redis_ok = False
    return jsonify({'redis': redis_ok, 'mysql': db.check_mysql()})


@app.route('/api/check_nickname', methods=['POST'])
def check_nickname():
    """检查昵称是否可用"""
    data = request.get_json()
    nickname = (data.get('nickname') or '').strip()
    if not (1 <= len(nickname) <= 32):
        return jsonify({'available': False, 'message': '昵称需为 1-32 个字符'})
    if redis_client.sismember(NICKNAME_SET_KEY, nickname):
        return jsonify({'available': False, 'message': '昵称已被占用'})
    return jsonify({'available': True})


@app.route('/api/keep_alive', methods=['POST'])
def keep_alive():
    """保持用户活跃状态"""
    nickname = session.get('nickname')
    if nickname:
        redis_client.sadd(ONLINE_USERS_KEY, nickname)
        redis_client.hset(ACTIVE_KEY, nickname, time.time())
    return jsonify({'success': True})


if __name__ == '__main__':
    db.start_archiver()
    # 初始化Redis数据结构
    try:
        # 测试Redis连接
        redis_client.ping()
        print("Redis连接成功")
    except redis.ConnectionError:
        print("警告: 无法连接到Redis，请确保Redis服务器正在运行")

    app.run(debug=True, port=5000)
