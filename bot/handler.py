"""Message handler — orchestrates: receive → commands/schedule → RAG → LLM → reply."""

from __future__ import annotations
import asyncio
import random
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from bot.ilink_client import ILinkClient, IncomingMessage
from bot.scheduler import TaskScheduler, parse_schedule
from bot.care import CareEngine
from bot.memes import MemeManager
from bot.gifs import GifManager
from bot.memory import MemoryManager
from ai.chat import ChatEngine
from ai.persona import PersonaManager
from rag.store import VectorStore
from rag.ingest import DocumentIngestor
from utils.config import Config
from utils.logger import log


class MessageHandler:
    """Handles incoming WeChat messages with RAG + AI pipeline."""

    def __init__(
        self,
        client: ILinkClient,
        chat_engine: ChatEngine,
        persona: PersonaManager,
        vector_store: VectorStore | None = None,
        scheduler: TaskScheduler | None = None,
        care: CareEngine | None = None,
        ingestor: DocumentIngestor | None = None,
        meme_manager: MemeManager | None = None,
        gif_manager: GifManager | None = None,
        memory: MemoryManager | None = None,
    ):
        self.client = client
        self.chat = chat_engine
        self.persona = persona
        self.vector_store = vector_store
        self.scheduler = scheduler
        self.care = care
        self.ingestor = ingestor
        self.meme_manager = meme_manager
        self.gif_manager = gif_manager
        self.memory = memory
        self.config = Config.get_instance()

        # SQLite for conversation history
        self.db_path = Path(__file__).parent.parent / "data" / "conversations.db"
        self._init_db()

        # Track per-user state
        self._user_locks: dict[str, asyncio.Lock] = {}
        # Debounce: buffer incoming messages per user + cooldown timer
        self._pending_msgs: dict[str, list[IncomingMessage]] = {}
        self._pending_tasks: dict[str, asyncio.Task] = {}
        self.cooldown = 3.0  # Wait 3 seconds after last message before replying

    # ----- Database -----

    def _init_db(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    text TEXT NOT NULL,
                    timestamp REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_user_time
                ON messages(user_id, timestamp)
            """)
            conn.commit()

    def _save_message(self, user_id: str, direction: str, text: str):
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO messages (user_id, direction, text, timestamp) VALUES (?, ?, ?, ?)",
                (user_id, direction, text, time.time()),
            )
            conn.commit()

    def _get_recent_messages(self, user_id: str, limit: int = 20) -> list[dict]:
        with sqlite3.connect(str(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT direction, text FROM messages WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [{"role": "user" if d == "in" else "assistant", "content": t}
                for d, t in reversed(rows)]

    # ----- RAG context -----

    async def _get_rag_context(self, query: str, user_id: str) -> str:
        if not self.vector_store:
            return ""
        try:
            results = self.vector_store.search(query, top_k=self.config.rag_top_k, filter_user=user_id)
            if not results:
                return ""
            parts = ["你和用户之前的聊天记录："]
            for i, r in enumerate(results, 1):
                parts.append(f"---\n{r['text'][:400]}")
            return "\n".join(parts)
        except Exception as e:
            log.warning(f"RAG search failed: {e}")
            return ""

    # ----- Command handling -----

    async def _handle_commands(self, msg: IncomingMessage) -> Optional[str]:
        """Try to handle the message as a command. Returns reply or None."""
        text = msg.text.strip()
        user_id = msg.from_user_id

        # /help
        if text in ("/help", "/帮助", "/指令"):
            return (
                "我能做的：\n"
                "设置提醒：3点提醒我喝水\n"
                "查看提醒：/tasks\n"
                "取消提醒：/cancel 编号\n"
                "学聊天记录：贴过来就行\n"
                "30分钟后叫我 / 明天8点喊我 / 每天22点提醒我睡觉 也行"
            )

        # /learn — ingest chat records
        if text.startswith("/learn"):
            return await self._cmd_learn(msg)

        # /remind <time> <message>
        if text.startswith("/remind"):
            return await self._cmd_remind(user_id, text, msg.context_token)

        # /tasks or /提醒
        if text in ("/tasks", "/提醒", "/任务"):
            return await self._cmd_list_tasks(user_id)

        # /cancel N
        if text.startswith("/cancel") or text.startswith("/取消"):
            return await self._cmd_cancel(user_id, text)

        return None

    async def _cmd_remind(self, user_id: str, text: str, context_token: str) -> str:
        """Explicit /remind command. Format: /remind 14:30 开会内容"""
        import re
        # /remind 14:30 message
        m = re.match(r"/remind\s+(\d{1,2}[:：]\d{2})\s+(.+)", text)
        if m:
            time_str = m.group(1)
            message = m.group(2).strip()
            hour, minute = map(int, time_str.replace("：", ":").split(":"))
            now = datetime.now()
            trigger = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if trigger <= now:
                trigger += __import__('datetime').timedelta(days=1)

            task_id = self.scheduler.add(
                user_id=user_id,
                message=message,
                trigger_at=trigger.timestamp(),
                context_token=context_token,
            )
            t = trigger.strftime("%H:%M")
            return random.choice([
                f"okk {t}叫你",
                f"好嘞 {t}提醒你「{message}」",
                f"记住了 {t}喊你",
                f"行 {t}准时提醒",
            ])

        # /remind 2026-06-02 14:30 message
        m = re.match(r"/remind\s+(\d{4}-\d{2}-\d{2}\s+\d{2}[:：]\d{2})\s+(.+)", text)
        if m:
            dt_str = m.group(1)
            message = m.group(2).strip()
            try:
                dt = datetime.strptime(dt_str.replace("：", ":"), "%Y-%m-%d %H:%M")
            except ValueError:
                return "日期格式不对，用 /remind 2026-06-02 14:30 内容 这样"
            task_id = self.scheduler.add(
                user_id=user_id,
                message=message,
                trigger_at=dt.timestamp(),
                context_token=context_token,
            )
            t = dt.strftime("%m/%d %H:%M")
            return random.choice([
                f"okk {t}叫你",
                f"好嘞 {t}提醒你「{message}」",
                f"记住了 {t}喊你",
            ])

        return "/remind 14:30 内容  或者  /remind 2026-06-02 14:30 内容"

    async def _cmd_list_tasks(self, user_id: str) -> str:
        if not self.scheduler:
            return "提醒功能坏了"
        tasks = self.scheduler.list_for_user(user_id)
        if not tasks:
            return "现在没有待办提醒\n跟我说\"3点提醒我喝水\"就能设"
        lines = ["你的提醒："]
        for t in tasks:
            repeat = "每天" if t["repeat_daily"] or t.get("repeat_weekly") else ""
            lines.append(f"  {repeat} {t['trigger_time']} — {t['message'][:30]}")
        return "\n".join(lines)

    async def _cmd_cancel(self, user_id: str, text: str) -> str:
        import re
        m = re.match(r"/(?:cancel|取消)\s+(\d+)", text)
        if not m:
            return "/cancel 编号  比如 /cancel 1\n用 /tasks 看编号"
        task_id = int(m.group(1))
        ok = self.scheduler.delete(task_id, user_id)
        return random.choice(["好 取消了", "okk 删了", "嗯嗯 已取消"]) if ok else "没找到这个提醒"

    async def _cmd_learn(self, msg: IncomingMessage) -> str:
        """Learn from pasted chat records."""
        if not self.ingestor or not self.vector_store:
            return "😅 知识库模块没启动，暂时学不了"

        # Remove the /learn command prefix
        text = msg.text
        if text.startswith("/learn"):
            text = text[6:].strip()
            if not text or text in ("", "开始", "帮我学"):
                return (
                    "把聊天记录贴给我就行\n\n"
                    "比如：\n"
                    "2024-01-15 14:30:25 张三\n"
                    "哈哈哈笑死我了\n"
                    "2024-01-15 14:30:30 我\n"
                    "是吧我也觉得\n\n"
                    "或者直接 /learn 然后贴内容"
                )

        user_id = msg.from_user_id

        # Auto-detect if it looks like chat logs
        import re
        is_chat = bool(re.search(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}', text[:500]))

        if is_chat:
            try:
                result = await self.ingestor.ingest_chat_log(
                    content=text,
                    file_name=f"wechat_learn_{int(time.time())}",
                    user_id=user_id,
                    format_type="auto",
                    your_name="",
                )
                if result.get("status") == "ok":
                    return f"学到了 从{result.get('messages', 0)}条消息里学了{result.get('chunks', 0)}段 以后聊天会参考的"
                else:
                    return f"没学好 {result.get('error', '未知错误')}"
            except Exception as e:
                log.error(f"Learn error: {e}")
                return f"学出错了 {e}"
        else:
            # Treat as plain text to learn
            try:
                result = await self.ingestor.ingest_text(
                    content=text,
                    file_name=f"learn_{int(time.time())}",
                    user_id=user_id,
                    title="手动投喂",
                )
                return f"记住了 {result.get('chunks', 0)}段内容"
            except Exception as e:
                log.error(f"Learn text error: {e}")
                return f"学习出错了 {e}"

    # ----- Scheduling detection -----

    async def _detect_and_schedule(self, msg: IncomingMessage) -> Optional[str]:
        """Try to parse the user's message as a scheduling request."""
        if not self.scheduler:
            return None

        result = parse_schedule(msg.text)
        if not result:
            return None

        task_id = self.scheduler.add(
            user_id=msg.from_user_id,
            message=result["message"],
            trigger_at=result["trigger_at"],
            context_token=msg.context_token,
            repeat_daily=result.get("repeat_daily", False),
            repeat_weekly=result.get("repeat_weekly", []),
        )

        dt = datetime.fromtimestamp(result["trigger_at"])
        if result.get("repeat_daily"):
            return random.choice([
                f"好 每天{dt.strftime('%H:%M')}提醒你",
                f"记住了 每天{dt.strftime('%H:%M')}喊你",
            ])
        elif result.get("repeat_weekly"):
            wdays = ["一","二","三","四","五","六","日"]
            w = ",".join(f"周{wdays[d]}" for d in result["repeat_weekly"])
            return f"行 每{w} {dt.strftime('%H:%M')}叫你"
        else:
            trigger_str = dt.strftime("今天%H:%M") if dt.date() == datetime.now().date() else dt.strftime("%m/%d %H:%M")
            return random.choice([
                f"okk {trigger_str}叫你",
                f"好嘞 {trigger_str}提醒你",
                f"记住了 {trigger_str}喊你",
            ])

    # ----- Main handler (with debounce) -----

    async def handle(self, msg: IncomingMessage):
        """Buffer incoming messages. Wait for cooldown before replying.

        If user sends multiple messages quickly (e.g., 3 messages in 1 second),
        the AI waits until the user stops for 3 seconds, then processes all
        buffered messages as one combined message.
        """
        user_id = msg.from_user_id

        # Init per-user state
        if user_id not in self._user_locks:
            self._user_locks[user_id] = asyncio.Lock()

        # Add to pending buffer
        async with self._user_locks[user_id]:
            if user_id not in self._pending_msgs:
                self._pending_msgs[user_id] = []
            self._pending_msgs[user_id].append(msg)

            # Cancel previous timer, start new one
            if user_id in self._pending_tasks:
                self._pending_tasks[user_id].cancel()

            self._pending_tasks[user_id] = asyncio.create_task(
                self._debounce_timer(user_id)
            )

    async def _debounce_timer(self, user_id: str):
        """Wait cooldown seconds, then flush buffered messages."""
        try:
            await asyncio.sleep(self.cooldown)

            async with self._user_locks[user_id]:
                msgs = self._pending_msgs.pop(user_id, [])
                self._pending_tasks.pop(user_id, None)

            if not msgs:
                return

            # Merge all messages into one
            if len(msgs) == 1:
                await self._handle_locked(msgs[0])
            else:
                # Combine texts from all buffered messages
                combined_text = "\n".join(m.text for m in msgs)
                # Use the last message's metadata for reply
                merged = IncomingMessage(
                    msg_id=msgs[-1].msg_id,
                    from_user_id=user_id,
                    to_user_id=msgs[-1].to_user_id,
                    text=combined_text,
                    context_token=msgs[-1].context_token,
                    raw=msgs[-1].raw,
                )
                log.info(f"📨 合并 {len(msgs)} 条消息 → {user_id[-12:]}")
                await self._handle_locked(merged)

        except asyncio.CancelledError:
            pass  # Timer was reset by a new message

    @staticmethod
    def _extract_memes(text: str) -> list[str]:
        """Extract {meme:name} tags from text. Returns list of meme names."""
        import re
        return re.findall(r'\{meme:([^}]+)\}', text)

    @staticmethod
    def _auto_split_reply(text: str) -> list[str]:
        """Force-split a long reply into multiple short messages at sentence breaks.

        Only splits replies > 100 chars, and produces at most 8 segments.
        """
        import re

        # Don't split short replies
        if len(text) <= 100:
            return [text]

        # Split at Chinese/English sentence endings
        sentences = re.split(r'(?<=[。！？!?\n])\s*', text)

        chunks = []
        current = ""
        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if current and len(current) + len(s) > 80:
                chunks.append(current.strip())
                current = s
            else:
                current = (current + s).strip() if current else s

        if current.strip():
            chunks.append(current.strip())

        # Cap at 8 segments to prevent runaway splitting
        if len(chunks) > 8:
            # Merge excess into the last chunk
            chunks = chunks[:7] + ["\n".join(chunks[7:])]

        return chunks if len(chunks) > 1 else [text]

    @staticmethod
    def _looks_like_pasted_chat(text: str) -> bool:
        """Detect if a message looks like pasted WeChat chat logs."""
        import re
        lines = text.strip().split("\n")
        if len(lines) < 2:
            return False
        # Check if at least 2 lines match timestamp+username pattern
        matches = 0
        for line in lines:
            if re.match(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{2}:\d{2}\s+.', line.strip()):
                matches += 1
        return matches >= 2

    async def _handle_locked(self, msg: IncomingMessage):
        user_id = msg.from_user_id
        text = msg.text

        log.info(f"📩 {user_id[-12:]}: {text[:60]}")
        self._save_message(user_id, "in", text)

        # Register user for proactive care
        if self.care:
            self.care.register_user(user_id)

        # Step 0: Auto-detect pasted chat logs (with timestamps, multi-line)
        if self._looks_like_pasted_chat(text) and self.ingestor:
            result = await self._cmd_learn(msg)
            if result and "✅" in result:
                self._save_message(user_id, "out", result)
                await self.client.send_message(to_user_id=user_id, text=result, context_token=msg.context_token)
                return

        # Step 1: Try explicit commands first (/remind, /tasks, /cancel, /help, /learn)
        cmd_reply = await self._handle_commands(msg)
        if cmd_reply is not None:
            self._save_message(user_id, "out", cmd_reply)
            await self.client.send_message(to_user_id=user_id, text=cmd_reply, context_token=msg.context_token)
            log.info(f"📤 {user_id[-12:]}: {cmd_reply[:60]}")
            return

        # Step 2: Try scheduling detection ("3点提醒我喝水")
        schedule_reply = await self._detect_and_schedule(msg)
        if schedule_reply is not None:
            self._save_message(user_id, "out", schedule_reply)
            await self.client.send_message(to_user_id=user_id, text=schedule_reply, context_token=msg.context_token)
            log.info(f"📤 {user_id[-12:]}: {schedule_reply[:60]}")
            return

        # Step 3: Normal AI chat
        await self.client.send_typing(user_id, True)
        try:
            rag_context = await self._get_rag_context(text, user_id)
            history = self._get_recent_messages(user_id, self.config.recent_messages)

            # Build system prompt with user profile (memory)
            system_prompt = self.persona.build_system_prompt()
            if self.memory:
                profile = self.memory.get(user_id)
                profile_text = profile.to_prompt_context()
                if profile_text:
                    system_prompt += f"\n\n## 关于用户（你记得的事，自然地融入对话，不要逐条背诵）\n{profile_text}"

            reply = await self.chat.generate(
                system_prompt=system_prompt,
                user_message=text,
                history=history,
                rag_context=rag_context,
            )
        finally:
            await self.client.send_typing(user_id, False)

        if not reply:
            reply = "抱歉，我暂时无法回复，请稍后再试 😅"

        # Anti-repetition: if AI just echoes user input, skip it
        if self._is_echo(text, reply):
            log.warning(f"AI repeated user input, ignoring: {reply[:50]}")
            reply = "啊我刚刚脑子短路了，再说一遍？😅"

        # Update user memory from this conversation
        if self.memory and reply:
            try:
                self.memory.update_from_conversation(user_id, text, reply)
            except Exception:
                pass

        # Split multi-segment replies and handle meme tags
        await self._send_reply(user_id, reply, msg.context_token)

    @staticmethod
    def _is_echo(user_text: str, ai_reply: str) -> bool:
        """Check if AI reply is just repeating the user's message."""
        user_clean = user_text.strip().replace("\n", "")
        reply_clean = ai_reply.strip().replace("\n", "")
        # If the reply is just the user's text repeated
        if len(user_clean) >= 2 and reply_clean == user_clean * 2:
            return True
        if len(user_clean) >= 2 and reply_clean == user_clean:
            return True
        # If reply is >90% the same short string repeated
        if len(reply_clean) > 20 and len(user_clean) >= 2:
            ratio = reply_clean.count(user_clean) * len(user_clean) / len(reply_clean)
            if ratio > 0.8:
                return True
        return False

    async def _send_reply(self, user_id: str, reply: str, context_token: str):
        """Send AI reply in segments, with meme images."""

        import re
        import traceback

        try:
            # Extract sticker tags: {meme:xxx} {gif:xxx} {sticker:xxx} {img:xxx}
            meme_names = re.findall(r'\{meme:([^}]+)\}', reply) if self.meme_manager else []
            gif_names = re.findall(r'\{gif:([^}]+)\}', reply) if self.gif_manager else []
            sticker_names = re.findall(r'\{(?:sticker|img):([^}]+)\}', reply) if self.meme_manager else []
            meme_names.extend(sticker_names)
            # Strip all sticker tags from text
            clean_reply = re.sub(r'\{(?:meme|gif|sticker|img):[^}]+\}', '', reply).strip()

            # 1) Split by explicit separator: |||
            segments = [s.strip() for s in clean_reply.split("|||") if s.strip()]

            # 2) Split by double newline (= paragraph break = new message)
            if len(segments) <= 1 and "\n\n" in clean_reply:
                segments = [s.strip() for s in clean_reply.split("\n\n") if s.strip()]

            # 3) If still one long block (>200 chars), auto-split by sentences
            if len(segments) <= 1 and len(clean_reply) > 200:
                segments = self._auto_split_reply(clean_reply)

            if not segments:
                segments = [clean_reply]

            # Send each text segment
            for i, seg in enumerate(segments):
                if i > 0:
                    await asyncio.sleep(0.6 + (i * 0.15))

                if not seg:
                    continue

                self._save_message(user_id, "out", seg)
                success = await self.client.send_message(
                    to_user_id=user_id, text=seg,
                    context_token=context_token if i == 0 else "",
                )
                if success:
                    log.info(f"📤 {user_id[-12:]}[{i+1}/{len(segments)}]: {seg[:40]}")
                else:
                    log.error(f"❌ Segment {i+1} failed")

            # Send GIF stickers first (animated, more fun!)
            if gif_names and self.gif_manager:
                await asyncio.sleep(0.8)
                for name in gif_names[:2]:
                    path = self.gif_manager.get_gif_path(name)
                    if not path and self.meme_manager:
                        path = self.meme_manager.get_meme_path(name)  # fallback
                    if path:
                        try:
                            ok = await self.client.send_image(user_id, str(path), "")
                            if ok:
                                log.info(f"🎞️ GIF {name} → {user_id[-12:]}")
                        except Exception as e:
                            log.error(f"GIF {name}: {e}")
                        await asyncio.sleep(0.8)  # GIFs take longer to send

            # Send static meme images
            if meme_names and self.meme_manager:
                for name in meme_names[:3]:
                    if name in (gif_names or []):
                        continue  # Already sent as GIF
                    await asyncio.sleep(0.5)
                    path = self.meme_manager.get_meme_path(name)
                    if path:
                        try:
                            ok = await self.client.send_image(user_id, str(path), "")
                            if ok:
                                log.info(f"🖼️ {name} → {user_id[-12:]}")
                        except Exception as e:
                            log.error(f"Meme {name}: {e}")

        except Exception as e:
            log.error(f"_send_reply error: {e}\n{traceback.format_exc()}")
            # Fallback: send the reply as-is
            self._save_message(user_id, "out", reply)
            await self.client.send_message(user_id, reply, context_token)
