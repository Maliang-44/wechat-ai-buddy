# 🤖 WeChat AI Buddy

一个**可以添加为微信联系人的 AI 好友**，通过腾讯官方 iLink API 接入微信，支持投喂聊天记录、文档来"训练"它，越聊越像真人。

## ✨ 功能

- 📱 **微信联系人** — 扫码登录，微信里多一个 AI 好友
- 🧠 **知识库训练** — 上传聊天记录、笔记、文档，AI 学会你的语境
- 🎭 **自定义人设** — 编辑 AI 的性格、说话风格
- 💬 **多轮对话记忆** — 记住聊过什么，不会忘
- 🌐 **Web 管理面板** — 浏览器操作，上传资料、编辑人设、查看对话
- 🔄 **24h 自动重连** — 官方 API 限制，自动续期
- ✅ **官方合法** — 基于腾讯 iLink Bot API，不需要 Hook/逆向

## 🚀 快速开始

### 1. 环境要求

- Python 3.10+
- Windows 11 / macOS / Linux
- 一个 Anthropic API Key（[获取地址](https://console.anthropic.com)）
- 一个微信号（建议用小号测试）

### 2. 安装依赖

```bash
cd wechat-ai-buddy
pip install -r requirements.txt
```

### 3. 配置

编辑 `config.yaml`：

```yaml
ai:
  api_key: "sk-ant-..."  # 你的 Anthropic API Key
  model: "claude-sonnet-4-6"

persona:
  name: "小AI"
  description: "一个随和、幽默的AI朋友"
  system_prompt: |
    你是{name}，{description}。
    ...（自定义人设）
```

### 4. 启动

```bash
python main.py
```

启动后会：
1. 在终端显示一个二维码图片路径
2. 打开图片，用微信扫描
3. 手机上确认登录
4. 连接成功！在微信里就能聊天了
5. 同时 Web 面板启动在 `http://localhost:8080`

### 5. 投喂资料（训练）

打开浏览器访问 `http://localhost:8080`：

- **📚 知识库** → 上传微信聊天记录导出 (.txt/.csv)
- AI 会学习聊天记录中的对话模式、语境、黑话
- 也支持上传任何文字资料（笔记、文章等）

## 📁 项目结构

```
wechat-ai-buddy/
├── main.py                 # 入口，启动 bot + web
├── config.yaml             # 配置文件
├── requirements.txt        # Python 依赖
├── bot/
│   ├── ilink_client.py     # iLink API：登录、收发消息
│   └── handler.py          # 消息处理：RAG → LLM → 回复
├── ai/
│   ├── chat.py             # Claude API 封装
│   └── persona.py          # 人设/System Prompt 管理
├── rag/
│   ├── store.py            # ChromaDB 向量存储
│   └── ingest.py           # 文档摄入（聊天记录/DOC/TXT等）
├── web/
│   ├── server.py           # FastAPI 管理 API
│   └── templates/
│       └── index.html      # Web 管理面板 UI
├── utils/
│   ├── config.py           # 配置加载
│   └── logger.py           # 日志
└── data/                   # 运行时数据（自动生成）
    ├── chroma/             # 向量数据库
    ├── conversations.db    # 对话历史
    └── bot_state.json      # 登录状态
```

## ⚙️ 配置说明

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `ai.api_key` | Anthropic API Key | (必填) |
| `ai.model` | 使用的模型 | `claude-sonnet-4-6` |
| `ai.max_tokens` | 每次回复最大 token | 1024 |
| `ai.temperature` | 创造力 (0-1) | 0.7 |
| `persona.name` | AI 的名字 | 小AI |
| `persona.system_prompt` | 系统提示词模板 | 内置默认 |
| `rag.embedding_model` | 向量嵌入模型 | paraphrase-multilingual-... |
| `rag.top_k` | 每次检索返回条数 | 5 |
| `rag.chunk_size` | 文本分块大小 | 500 |
| `memory.recent_messages` | 保留最近 N 条对话 | 20 |
| `web.port` | Web 面板端口 | 8080 |
| `web.password` | Web 面板密码 (留空=无密码) | (空) |

## 🔒 安全提示

- **用小号测试** — 虽然 iLink 是官方 API，但建议先用不重要的微信号
- **API Key 安全** — 不要分享 config.yaml 中的 API Key
- **Web 面板** — 默认只监听 127.0.0.1，只在本机可访问
- **对话隐私** — 所有聊天记录存在本地 `data/` 目录

## ❓ 常见问题

**Q: 为什么别人加不了我的 AI 联系人？**
A: iLink Bot 是绑定到你自己的微信号的。别人直接给你的微信号发消息，AI 会自动回复。

**Q: 群聊能用吗？**
A: iLink API 目前主要支持私聊（DM），群聊功能受限。

**Q: 24 小时后怎么办？**
A: Bot 会自动在 23 小时时重新连接，你需要在手机上重新确认。

**Q: 能用其他 AI 模型吗？**
A: 只需要修改 `config.yaml` 中的 AI 配置。ChatEngine 使用 Anthropic SDK，替换为 OpenAI 等其他 SDK 也很容易。

**Q: 怎么停止？**
A: 按 `Ctrl+C`。

## 📄 许可证

MIT License
