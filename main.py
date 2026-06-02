#!/usr/bin/env python3
"""
WeChat AI Buddy — 一个可以添加为微信联系人的 AI 好友

功能：
  - 通过腾讯 iLink 官方 API 接入微信个人号
  - RAG 知识库：投喂聊天记录、文档来"训练" AI
  - Claude API 驱动对话
  - Web 管理面板

使用：
  1. 编辑 config.yaml，填入你的 Anthropic API Key
  2. 运行: python main.py
  3. 扫描终端显示的二维码登录微信
  4. 打开 http://localhost:8080 进入管理面板
"""

from __future__ import annotations
import asyncio
import os
import sys
import threading
from pathlib import Path

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

from utils.config import Config
from utils.logger import log, setup_logger
from bot.ilink_client import ILinkClient
from bot.handler import MessageHandler
from bot.scheduler import TaskScheduler
from bot.care import CareEngine
from bot.memes import MemeManager
from bot.gifs import GifManager
from bot.memory import MemoryManager
from ai.chat import ChatEngine
from ai.persona import PersonaManager
from rag.store import VectorStore
from rag.ingest import DocumentIngestor
from web.server import app, run_web
import web.server as web_server


async def main():
    setup_logger(level=20)  # INFO

    log.info("=" * 50)
    log.info("🦀 WeChat AI Buddy — 启动中...")
    log.info("=" * 50)

    # ---- Load config ----
    config = Config.get_instance()
    api_key = config.api_key
    if not api_key or api_key == "YOUR_ANTHROPIC_API_KEY_HERE":
        log.error("请先在 config.yaml 中设置 ai.api_key (Anthropic API Key)")
        log.error("或设置环境变量: set AI_API_KEY=your-key (Windows)")
        return 1

    # ---- Init components ----
    log.info("初始化 AI 引擎...")
    chat_engine = ChatEngine(config)
    persona = PersonaManager(config)

    log.info("初始化向量存储...")
    try:
        vector_store = VectorStore(config)
        ingestor = DocumentIngestor(vector_store, config)
    except Exception as e:
        log.warning(f"向量存储初始化失败 (内存不足？), 跳过RAG: {e}")
        vector_store = None
        ingestor = None

    log.info("初始化定时提醒...")
    scheduler = TaskScheduler()

    log.info("初始化主动关怀引擎...")
    care = CareEngine(config)
    care.set_chat_engine(chat_engine)  # For AI-generated daily greetings
    care.set_send_callback(
        lambda user_id, text, ctx: client.send_message(user_id, text, ctx)
    )

    log.info("初始化用户记忆系统...")
    memory = MemoryManager()

    log.info("初始化表情包库...")
    memes = MemeManager()
    gifs = GifManager()

    log.info("初始化 iLink 客户端...")
    client = ILinkClient(config)

    # Wire up message handler
    handler = MessageHandler(
        client=client,
        chat_engine=chat_engine,
        persona=persona,
        vector_store=vector_store,
        scheduler=scheduler,
        care=care,
        ingestor=ingestor,
        meme_manager=memes,
        gif_manager=gifs,
        memory=memory,
    )
    client.on_message = handler.handle

    # Wire scheduler's send callback
    scheduler.set_send_callback(
        lambda user_id, text, ctx: client.send_message(user_id, text, ctx)
    )

    # Expose to web panel (before login, so /login page works)
    web_server.bot_client = client
    web_server.vector_store = vector_store
    web_server.ingestor = ingestor
    web_server.persona_mgr = persona
    web_server.scheduler = scheduler
    web_server.care_engine = care
    web_server.meme_manager = memes

    # ---- Start web server FIRST (so /login works on headless servers) ----
    web_host = config.get("web.host", "0.0.0.0")
    web_port = int(os.environ.get("PORT", config.get("web.port", 8080)))
    web_thread = threading.Thread(
        target=run_web,
        args=(web_host, web_port),
        daemon=True,
    )
    web_thread.start()
    await asyncio.sleep(1)  # Let web server start

    log.info(f"🌐 Web 面板: http://{web_host}:{web_port}")
    log.info(f"📱 扫码登录页: http://{web_host}:{web_port}/login")

    # ---- Login to WeChat ----
    log.info("正在获取微信登录二维码...")
    logged_in = await client.login()
    if not logged_in:
        log.error("微信登录失败，请重试。访问 /login 页面重新扫码")
        log.info("保持运行等待重新登录...")
        # Keep running so user can restart later
        while True:
            await asyncio.sleep(3600)

    log.info(f"✅ 已连接！Bot ID: {client.state.ilink_bot_id}")
    log.info(f"📱 现在可以在微信中向这个账号发送消息了！")

    # ---- Start scheduler ----
    scheduler_task = asyncio.create_task(scheduler.run_forever())

    # ---- Start care engine ----
    care_task = asyncio.create_task(care.run_forever())

    # ---- Reconnect scheduler ----
    async def auto_reconnect():
        reconnect_hours = config.get("ilink.reconnect_hours", 23)
        while True:
            await asyncio.sleep(reconnect_hours * 3600)
            log.info("🔄 自动重连中...")
            try:
                await client.reconnect()
                log.info("✅ 重连成功")
            except Exception as e:
                log.error(f"❌ 重连失败: {e}")

    reconnect_task = asyncio.create_task(auto_reconnect())

    # ---- Main poll loop ----
    try:
        await client.run_forever()
    except KeyboardInterrupt:
        log.info("收到退出信号...")
    finally:
        reconnect_task.cancel()
        scheduler_task.cancel()
        care_task.cancel()
        await scheduler.stop()
        await care.stop()
        await client.stop()
        log.info("👋 再见！")

    return 0


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 0
    sys.exit(exit_code or 0)
