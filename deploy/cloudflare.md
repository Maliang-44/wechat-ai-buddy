# Cloudflare 免费部署（电脑开着就行）

不买服务器，用 Cloudflare Tunnel 把本地电脑的 bot 暴露到公网。
**完全免费**，获得一个 `https://xxx.trycloudflare.com` 域名。

---

## 第一步：安装 cloudflared

打开 PowerShell（管理员），运行：

```powershell
winget install Cloudflare.cloudflared
```

或者去 https://github.com/cloudflare/cloudflared/releases 下载 Windows 版。

---

## 第二步：启动隧道

```powershell
cloudflared tunnel --url http://localhost:8080
```

第一次运行会自动生成一个 `https://随机名字.trycloudflare.com` 的地址。

终端会显示：
```
INF Requesting new quick Tunnel on trycloudflare.com...
INF +--------------------------------------------------------------------------------------------+
INF |  Your quick Tunnel has been created! Visit it at (it may take some time to be reachable):  |
INF |  https://happy-fox-42.trycloudflare.com                                                     |
INF +--------------------------------------------------------------------------------------------+
```

**复制那个 `https://xxx.trycloudflare.com` 地址**，这就是你的公网访问地址。

---

## 第三步：访问 Web 面板

浏览器打开 `https://你的地址.trycloudflare.com/login`

用手机微信扫描页面上的二维码 → 完成！

---

## 让它在后台一直跑

新建一个 PowerShell 脚本 `start-tunnel.ps1`：

```powershell
# 自动重启隧道
while ($true) {
    cloudflared tunnel --url http://localhost:8080
    Start-Sleep -Seconds 5
    Write-Host "隧道断开，重新连接..."
}
```

或者用 Windows 任务计划程序设置开机自启。

---

## 注意

- 电脑必须开着、连着网
- 免费域名的网址每次重启会变，固定域名需要绑定自己的域名到 Cloudflare
- 如果你有自己的域名托管在 Cloudflare，可以绑固定域名：

```powershell
cloudflared tunnel login    # 先登录 Cloudflare 账号
cloudflared tunnel create wechat-bot
# 然后在 Cloudflare DNS 里创建 CNAME 记录指向隧道
```

---

## 成本总结

| 方案 | 费用 | 稳定性 |
|------|------|--------|
| Cloudflare Tunnel | 免费 | 电脑得开着 |
| 腾讯云轻量服务器 | ~¥28/月 | 24小时在线 |
| N100 迷你主机放家里 | ~¥500一次 | 24小时、功耗6W |
