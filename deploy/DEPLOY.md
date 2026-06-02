# 把 AI 部署到云服务器（24小时在线）

手机有网就能聊，电脑关机也没事。

---

## 方案一：云服务器（最推荐）

### 怎么买

| 平台 | 最低配置 | 价格 |
|------|----------|------|
| 腾讯云轻量 | 2核2G | ~¥40/月（新用户 ¥28/月） |
| 阿里云 ECS | 2核2G | ~¥50/月 |
| 京东云 | 2核2G | ~¥30/月 |

> 选 Ubuntu 22.04 系统，2核2G 就够用。

### 部署步骤（5分钟）

**1. 复制代码到服务器**

在 PowerShell 里运行（替换成你的服务器 IP）：

```powershell
scp -r C:\Users\maliang\wechat-ai-buddy root@你的IP:/root/wechat-ai-buddy
```

**2. SSH 登录服务器**

```powershell
ssh root@你的IP
```

**3. 一键安装**

```bash
cd /root/wechat-ai-buddy
chmod +x deploy/setup.sh
bash deploy/setup.sh
```

**4. 配置 API Key**

```bash
nano /root/wechat-ai-buddy/config.yaml
# 把 api_key 那一行改成你的 Key，Ctrl+X 保存
```

**5. 启动！**

```bash
sudo systemctl start wechat-ai-buddy
```

**6. 扫码登录**

浏览器打开 `http://你的服务器IP:8080/login`

用微信扫描页面上的二维码，手机上确认一下。

**搞定！** 现在关机都没事，服务器永远在线。

---

## 方案二：免费方案（有坑）

| 平台 | 限制 |
|------|------|
| Render.com | 15分钟没请求就休眠 |
| Railway.app | 每月 $5 免费额度 |

如果只是自己偶尔聊聊，可以试试。但因为会休眠，体验不好。

---

## 方案三：家里的迷你主机

买个 N100 迷你主机（~¥500），放家里插着电：

- 功耗只有 6W，电费忽略不计
- 装个 Ubuntu 系统
- 和云服务器一样的部署步骤
- 一次性付费，永久免费

---

## 常用运维命令

```bash
# 查看是否在运行
sudo systemctl status wechat-ai-buddy

# 看日志
sudo journalctl -u wechat-ai-buddy -f

# 重启
sudo systemctl restart wechat-ai-buddy

# 停止
sudo systemctl stop wechat-ai-buddy

# 重新扫码登录（旧的过期了）
# 1. 删除旧状态
rm /root/wechat-ai-buddy/data/bot_state.json
# 2. 重启服务
sudo systemctl restart wechat-ai-buddy
# 3. 打开浏览器登录页重新扫码
```
