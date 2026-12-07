document.addEventListener('DOMContentLoaded', function() {
    const messageForm = document.getElementById('messageForm');
    const messageInput = document.getElementById('messageInput');
    const messagesContainer = document.getElementById('messages');
    const userList = document.getElementById('userList');
    const onlineCount = document.getElementById('onlineCount');
    const lastMessageTime = document.getElementById('lastMessageTime');
    
    let lastMessage = '';
    let lastMessageTimestamp = 0;
    let refreshInterval;
    let keepAliveInterval;
    
    // 初始化
    function init() {
        loadMessages();
        startAutoRefresh();
        startKeepAlive();
        messageInput.focus();
        
        // 监听窗口关闭事件
        window.addEventListener('beforeunload', function() {
            // 发送心跳停止信号（可选）
            clearInterval(keepAliveInterval);
        });
    }
    
    // 加载消息
    function loadMessages() {
        fetch('/api/messages')
            .then(response => {
                if (response.status === 401) {
                    // 未登录，跳转到登录页面
                    window.location.href = '/login';
                    return;
                }
                return response.json();
            })
            .then(data => {
                if (data) {
                    updateMessages(data.messages);
                    updateOnlineUsers(data.online_users);
                }
            })
            .catch(error => {
                console.error('加载消息错误:', error);
            });
    }
    
    // 更新消息显示
    function updateMessages(messages) {
        messagesContainer.innerHTML = '';
        
        messages.forEach(msg => {
            const messageElement = createMessageElement(msg);
            messagesContainer.appendChild(messageElement);
        });
        
        // 滚动到底部
        scrollToBottom();
    }
    
    // 创建消息元素
    function createMessageElement(msg) {
        const div = document.createElement('div');
        div.className = 'message';
        
        // 判断是否是自己发送的消息
        const currentUser = document.getElementById('currentUser').textContent;
        if (msg.nickname === currentUser) {
            div.classList.add('own');
        } else {
            div.classList.add('other');
        }
        
        div.innerHTML = `
            <div class="message-header">
                <span class="message-sender">${escapeHtml(msg.nickname)}</span>
                <span class="message-time">${msg.time}</span>
            </div>
            <div class="message-content">${escapeHtml(msg.message)}</div>
        `;
        
        return div;
    }
    
    // 更新在线用户列表
    function updateOnlineUsers(users) {
        userList.innerHTML = '';
        onlineCount.textContent = users.length;
        
        users.forEach(user => {
            const li = document.createElement('li');
            li.textContent = escapeHtml(user);
            
            // 高亮当前用户
            const currentUser = document.getElementById('currentUser').textContent;
            if (user === currentUser) {
                li.style.borderLeftColor = '#ff4757';
                li.style.fontWeight = 'bold';
            }
            
            userList.appendChild(li);
        });
    }
    
    // 发送消息
    messageForm.addEventListener('submit', function(e) {
        e.preventDefault();
        
        const message = messageInput.value.trim();
        
        if (!message) {
            alert('消息不能为空');
            return;
        }
        
        // 检查是否与上条消息相同且在2分钟内
        const now = Date.now() / 1000; // 转换为秒
        if (message === lastMessage && (now - lastMessageTimestamp) < 120) {
            const remainingTime = Math.ceil(120 - (now - lastMessageTimestamp));
            alert(`两分钟内不能发送重复消息，请等待 ${remainingTime} 秒`);
            return;
        }
        
        // 发送消息到服务器
        fetch('/api/messages', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ message: message })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                // 清空输入框
                messageInput.value = '';
                
                // 记录最后发送的消息和时间
                lastMessage = message;
                lastMessageTimestamp = Date.now() / 1000;
                
                // 更新最后消息时间显示
                updateLastMessageTime();
                
                // 重新加载消息
                loadMessages();
            } else {
                alert(data.message);
            }
        })
        .catch(error => {
            console.error('发送消息错误:', error);
            alert('发送失败，请重试');
        });
    });
    
    // 更新最后消息时间显示
    function updateLastMessageTime() {
        if (lastMessageTimestamp > 0) {
            const now = Date.now() / 1000;
            const remaining = Math.max(0, 120 - (now - lastMessageTimestamp));
            
            if (remaining > 0) {
                lastMessageTime.textContent = 
                    `最后发送: "${lastMessage}" - 剩余 ${Math.ceil(remaining)} 秒后可再次发送`;
                lastMessageTime.style.color = '#ff4757';
            } else {
                lastMessageTime.textContent = '可以发送新消息';
                lastMessageTime.style.color = '#28a745';
            }
        }
    }
    
    // 开始自动刷新
    function startAutoRefresh() {
        refreshInterval = setInterval(loadMessages, 3000); // 每3秒刷新一次
    }
    
    // 保持活跃状态
    function startKeepAlive() {
        keepAliveInterval = setInterval(() => {
            fetch('/api/keep_alive', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                }
            }).catch(error => console.error('保持活跃错误:', error));
            
            // 更新最后消息时间显示
            if (lastMessageTimestamp > 0) {
                updateLastMessageTime();
            }
        }, 30000); // 每30秒发送一次心跳
    }
    
    // 滚动到底部
    function scrollToBottom() {
        const container = document.querySelector('.messages-container');
        container.scrollTop = container.scrollHeight;
    }
    
    // HTML转义函数
    function escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
    
    // 输入框按键事件
    messageInput.addEventListener('keydown', function(e) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            messageForm.dispatchEvent(new Event('submit'));
        }
    });
    
    // ===== 历史翻页（从 MySQL 查，不走缓存）=====
    let historyMode = false;
    let historyPage = 1;

    const prevBtn = document.getElementById('prevPage');
    const backBtn = document.getElementById('backToHot');
    const pageInfo = document.getElementById('pageInfo');
    if (prevBtn && backBtn) {
        prevBtn.addEventListener('click', function() {
            historyMode = true;
            historyPage += 1;
            loadHistory(historyPage);
        });
        backBtn.addEventListener('click', function() {
            historyMode = false;
            historyPage = 1;
            pageInfo.textContent = '当前：热消息（最近 20 条）';
            loadMessages();
        });
    }

    function loadHistory(page) {
        fetch('/api/history?page=' + page)
            .then(r => r.json())
            .then(data => {
                if (!data.messages || data.messages.length === 0) {
                    pageInfo.textContent = '已经是最早一页，没有更多历史了';
                    return;
                }
                updateMessages(data.messages);
                pageInfo.textContent = '历史第 ' + page + ' 页（每页 20 条）';
                if (!data.has_more) {
                    prevBtn.disabled = true;
                    pageInfo.textContent += ' · 最早一页';
                } else {
                    prevBtn.disabled = false;
                }
            })
            .catch(e => console.error('历史加载失败:', e));
    }

    // 热消息自动刷新时，若处于历史模式则跳过，避免覆盖翻页内容
    const origLoadMessages = loadMessages;
    loadMessages = function() {
        if (historyMode) return;
        origLoadMessages();
    };

    // 降级检测：MySQL 不可用时显示提示横幅（每轮刷新时顺带检查）
    function checkDegraded() {
        fetch('/api/health')
            .then(r => r.json())
            .then(d => {
                const banner = document.getElementById('degradedBanner');
                if (banner) banner.style.display = (d.mysql === false) ? 'block' : 'none';
            })
            .catch(() => {});
    }
    checkDegraded();
    setInterval(checkDegraded, 3000);

    // 初始化应用
    init();
});