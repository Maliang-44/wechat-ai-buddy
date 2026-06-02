# Render 免费部署（电脑不用开，真免费）

Render.com 免费套餐：750小时/月 = 够跑一个服务 24/7。
用 UptimeRobot 定时访问防止休眠，实现永久在线。

---

## 第一步：注册 Render + 上传代码到 GitHub

1. 打开 https://render.com → 用 GitHub 账号登录
2. 把项目推到一个 GitHub 仓库：

```powershell
# 在你的 wechat-ai-buddy 目录下
git init
git add .
git commit -m "deploy"
# 去 github.com 新建一个仓库，然后：
git remote add origin https://github.com/你的用户名/wechat-ai-buddy.git
git push -u origin main
```

---

## 第二步：配置 Render

1. Render 控制台 → **New +** → **Web Service**
2. 选择你的 GitHub 仓库
3. 配置：

| 设置 | 值 |
|------|-----|
| Name | wechat-ai-buddy |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python main.py` |
| Instance Type | **Free** |

4. 添加环境变量：

```
AI_API_KEY = 你的DeepSeek API Key
AI_PROVIDER = openai
AI_BASE_URL = https://api.deepseek.com/v1
AI_MODEL = deepseek-chat
WEB_HOST = 0.0.0.0
PORT = 8080
```

5. 点 **Create Web Service**

---

## 第三步：防止休眠（关键！）

Render 免费服务 **15 分钟没请求就休眠**。用 UptimeRobot 搞定：

1. 打开 https://uptimerobot.com → 免费注册
2. **Add New Monitor** → HTTP(s)
3. URL 填：`https://你的服务名.onrender.com/api/status`
4. 监控间隔选 **5 分钟**
5. 保存

这样每 5 分钟有人访问一次你的 bot，**永远不会休眠**。

---

## 第四步：扫码登录

服务启动后，打开 `https://你的服务名.onrender.com/login`

用微信扫页面上的二维码 → 完成！

---

## 第六步：夜间重启（可选）

免费 Render 偶尔会重启。bot 会加载保存的登录状态，大多数情况下不用重新扫码。

如果 bot 断了，重新访问 `/login` 扫码即可。

---

## 成本：¥0

| 服务 | 用途 | 费用 |
|------|------|------|
| Render | 跑 Python 程序 | 免费 |
| UptimeRobot | 防止休眠 | 免费 |
| GitHub | 存代码 | 免费 |
| DeepSeek API | AI 回复 | ¥2/百万token |
| **合计** | | **≈ ¥0/月** |

---

## 注意

- 免费 Render 的硬盘是临时的，重启后 `data/` 目录会清空
- 记忆和对话历史会丢失（可以后续加云存储）
- 但 bot 会一直跑着，随时能聊天
