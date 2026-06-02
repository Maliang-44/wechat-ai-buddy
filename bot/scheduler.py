"""Scheduled tasks — AI can proactively send messages at specified times.

Supports natural-language scheduling like:
  - "3点提醒我喝水"
  - "30分钟后叫我"
  - "明天早上8点叫我起床"
  - "每天晚上10点提醒我睡觉"
  - "/remind 2026-06-02 14:30 开会"
"""

from __future__ import annotations
import asyncio
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Callable, Awaitable

from utils.logger import log


@dataclass
class ScheduledTask:
    id: int = 0
    user_id: str = ""
    message: str = ""
    trigger_at: float = 0.0          # Unix timestamp
    repeat_daily: bool = False        # Daily repeat
    repeat_weekly: list[int] = field(default_factory=list)  # [0=Mon, 6=Sun]
    created_at: float = 0.0
    context_token: str = ""           # Last context_token for sending

    @property
    def trigger_datetime(self) -> datetime:
        return datetime.fromtimestamp(self.trigger_at)

    @property
    def is_due(self) -> bool:
        return time.time() >= self.trigger_at


class TaskScheduler:
    """Manages and executes scheduled tasks."""

    def __init__(self, db_path: str | None = None):
        if db_path is None:
            db_path = str(Path(__file__).parent.parent / "data" / "scheduled_tasks.db")
        self.db_path = db_path
        self._running = False
        self._send_callback: Optional[Callable[[str, str, str], Awaitable[bool]]] = None
        self._init_db()

    def _init_db(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    message TEXT NOT NULL,
                    trigger_at REAL NOT NULL,
                    repeat_daily INTEGER DEFAULT 0,
                    repeat_weekly TEXT DEFAULT '[]',
                    created_at REAL NOT NULL,
                    context_token TEXT DEFAULT '',
                    completed INTEGER DEFAULT 0
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_trigger ON tasks(trigger_at, completed)")
            conn.commit()

    # ---- CRUD ----

    def add(
        self,
        user_id: str,
        message: str,
        trigger_at: float,
        context_token: str = "",
        repeat_daily: bool = False,
        repeat_weekly: list[int] | None = None,
    ) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(
                """INSERT INTO tasks (user_id, message, trigger_at, repeat_daily,
                   repeat_weekly, created_at, context_token)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id, message, trigger_at,
                    int(repeat_daily),
                    json.dumps(repeat_weekly or []),
                    time.time(), context_token,
                ),
            )
            conn.commit()
            task_id = cursor.lastrowid
            dt = datetime.fromtimestamp(trigger_at).strftime("%m/%d %H:%M")
            repeat = "每天" if repeat_daily else "单次"
            log.info(f"📅 新任务 #{task_id}: [{repeat}] {dt} → {user_id[-12:]}: {message[:30]}")
            return task_id

    def delete(self, task_id: int, user_id: str | None = None) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            if user_id:
                cursor = conn.execute("DELETE FROM tasks WHERE id=? AND user_id=?", (task_id, user_id))
            else:
                cursor = conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            conn.commit()
            return cursor.rowcount > 0

    def list_for_user(self, user_id: str, limit: int = 20) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                """SELECT id, message, trigger_at, repeat_daily, repeat_weekly, created_at, completed
                   FROM tasks WHERE user_id=? AND completed=0
                   ORDER BY trigger_at ASC LIMIT ?""",
                (user_id, limit),
            ).fetchall()

        return [self._row_to_dict(r) for r in rows]

    def list_all(self, limit: int = 50) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                """SELECT id, user_id, message, trigger_at, repeat_daily, repeat_weekly, created_at, completed
                   FROM tasks WHERE completed=0
                   ORDER BY trigger_at ASC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _row_to_dict(self, row) -> dict:
        return {
            "id": row[0],
            "user_id": row[1] if len(row) > 1 else "",
            "message": row[2] if len(row) > 2 else "",
            "trigger_at": row[3] if len(row) > 3 else 0,
            "trigger_time": datetime.fromtimestamp(row[3]).strftime("%m/%d %H:%M") if len(row) > 3 and row[3] else "",
            "repeat_daily": bool(row[4]) if len(row) > 4 else False,
            "repeat_weekly": json.loads(row[5]) if len(row) > 5 and row[5] else [],
            "created_at": row[6] if len(row) > 6 else 0,
            "completed": bool(row[7]) if len(row) > 7 else False,
        }

    def get_due_tasks(self) -> list[dict]:
        """Get tasks that should be triggered now."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                """SELECT id, user_id, message, trigger_at, repeat_daily, repeat_weekly, context_token
                   FROM tasks WHERE completed=0 AND trigger_at <= ?""",
                (time.time(),),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    # ---- Execution ----

    def set_send_callback(self, cb: Callable[[str, str, str], Awaitable[bool]]):
        """Set callback for sending messages: async fn(user_id, text, context_token) -> bool."""
        self._send_callback = cb

    async def _mark_completed(self, task_id: int):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE tasks SET completed=1 WHERE id=?", (task_id,))
            conn.commit()

    async def _reschedule(self, task: dict):
        """Reschedule a recurring task."""
        now = time.time()
        old_trigger = task["trigger_at"]

        if task["repeat_daily"]:
            # Next occurrence: same time tomorrow
            dt = datetime.fromtimestamp(old_trigger)
            next_dt = dt + timedelta(days=1)
            # Make sure it's in the future
            while next_dt.timestamp() <= now:
                next_dt += timedelta(days=1)
            new_trigger = next_dt.timestamp()
        elif task.get("repeat_weekly"):
            # Next occurrence: same time next matching weekday
            new_trigger = old_trigger + 7 * 24 * 3600
            while new_trigger <= now:
                new_trigger += 7 * 24 * 3600
        else:
            return  # Not recurring

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET trigger_at=?, completed=0 WHERE id=?",
                (new_trigger, task["id"]),
            )
            conn.commit()

    async def _execute_task(self, task: dict):
        """Execute a due task: send the message."""
        user_id = task.get("user_id", "")
        message = task.get("message", "")
        context_token = task.get("context_token", "")

        if not self._send_callback:
            log.warning(f"Cannot execute task #{task['id']}: no send callback")
            return

        # Prefix the scheduled message
        full_text = f"⏰ 提醒：{message}"

        try:
            success = await self._send_callback(user_id, full_text, context_token)
            if success:
                log.info(f"✅ 已发送提醒 #{task['id']} → {user_id[-12:]}: {message[:30]}")
                # Handle recurrence
                if task.get("repeat_daily") or task.get("repeat_weekly"):
                    await self._reschedule(task)
                else:
                    await self._mark_completed(task["id"])
            else:
                log.error(f"❌ 提醒发送失败 #{task['id']}")
        except Exception as e:
            log.error(f"❌ 执行提醒 #{task['id']} 出错: {e}")

    # ---- Main loop ----

    async def run_forever(self, check_interval: float = 15.0):
        """Main loop: check for due tasks every N seconds."""
        self._running = True
        log.info("⏰ 定时任务调度器已启动 (每15秒检查一次)")

        while self._running:
            try:
                due = self.get_due_tasks()
                for task in due:
                    await self._execute_task(task)
            except Exception as e:
                log.error(f"调度器错误: {e}")

            await asyncio.sleep(check_interval)

    async def stop(self):
        self._running = False


# ---------------------------------------------------------------------------
# Natural language scheduling parser
# ---------------------------------------------------------------------------

TIME_UNITS = {
    "秒": 1, "秒钟": 1,
    "分钟": 60, "分": 60,
    "小时": 3600, "时": 3600, "钟头": 3600,
    "天": 86400, "日": 86400,
    "周": 604800, "星期": 604800, "礼拜": 604800,
}

WEEKDAY_MAP = {
    "周一": 0, "星期一": 0, "礼拜一": 0,
    "周二": 1, "星期二": 1, "礼拜二": 1,
    "周三": 2, "星期三": 2, "礼拜三": 2,
    "周四": 3, "星期四": 3, "礼拜四": 3,
    "周五": 4, "星期五": 4, "礼拜五": 4,
    "周六": 5, "星期六": 5, "礼拜六": 5,
    "周日": 6, "星期天": 6, "星期日": 6, "礼拜天": 6, "礼拜日": 6,
}

NUMBER_WORDS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "半": 0.5,
}


def parse_schedule(text: str) -> Optional[dict]:
    """Try to parse a natural-language scheduling request.

    Returns None if no scheduling intent detected, or:
      {trigger_at: float, message: str, repeat_daily: bool, repeat_weekly: [int]}
    """
    text = text.strip()

    # --- Pattern 1: Explicit /remind command ---
    m = re.match(r"/remind\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+(.+)", text)
    if m:
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
            return {"trigger_at": dt.timestamp(), "message": m.group(2).strip(), "repeat_daily": False, "repeat_weekly": []}
        except ValueError:
            pass

    # --- Pattern 2: "X分钟后/小时后/天后 提醒我/叫我 Y" ---
    m = re.match(r"(\d+\.?\d*)\s*(分钟|分|小时|时|天|日|周|秒)\s*(后|以后|之后)\s*(?:提醒我|叫我|告诉我|喊我|通知我|关心我|主动关心我|主动找我|找我聊天|找我说话|找我|联系我|发消息给我|记得|别忘了)\s*(.*)", text)
    if m:
        num = float(m.group(1))
        unit = m.group(2)
        action = m.group(4).strip() or "时间到了～"
        delay = num * TIME_UNITS.get(unit, 60)
        return {"trigger_at": time.time() + delay, "message": action, "repeat_daily": False, "repeat_weekly": []}

    # --- Pattern 3: "X点/Y分 提醒我 Z" ---
    m = re.match(r"(\d{1,2})[点:：](\d{1,2})?\s*(?:分)?\s*(?:提醒我|叫我|喊我|通知我|告诉我|关心我|主动关心我|主动找我|找我聊天|找我说话|找我|联系我|发消息给我|记得|别忘了)\s*(.*)", text)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        message = m.group(3).strip() or "时间到了，该关心你啦～"

        now = datetime.now()
        trigger = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if trigger <= now:
            trigger += timedelta(days=1)  # Tomorrow

        return {"trigger_at": trigger.timestamp(), "message": message, "repeat_daily": False, "repeat_weekly": []}

    # --- Pattern 4: "每天早上/晚上 X点 Y" ---
    m = re.match(r"每天\s*(早上|上午|中午|下午|晚上|夜里)?\s*(\d{1,2})[点:：](\d{1,2})?\s*(?:分)?\s*(提醒我|叫我|喊我|关心我|主动关心我|主动找我|找我聊天|找我|记得|别忘了)?\s*(.*)", text)
    if m:
        period = m.group(1) or ""
        hour = int(m.group(2))
        minute = int(m.group(3)) if m.group(3) else 0
        message = (m.group(5) or "").strip() or "该来关心你啦～"

        # Adjust hour for period
        if "下午" in period and hour < 12:
            hour += 12
        elif "晚上" in period and hour < 12:
            hour += 12
        elif "中午" in period and hour < 12:
            hour = max(hour, 12)

        now = datetime.now()
        trigger = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if trigger <= now:
            trigger += timedelta(days=1)

        return {"trigger_at": trigger.timestamp(), "message": message, "repeat_daily": True, "repeat_weekly": []}

    # --- Pattern 5: "明天/后天 X点 Y" ---
    m = re.match(r"(明天|后天|大后天)\s*(早上|上午|中午|下午|晚上)?\s*(\d{1,2})[点:：](\d{1,2})?\s*(?:分)?\s*(提醒我|叫我|喊我|关心我|主动关心我|主动找我|找我聊天|找我|记得|别忘了)?\s*(.*)", text)
    if m:
        day_offset = {"明天": 1, "后天": 2, "大后天": 3}.get(m.group(1), 1)
        period = m.group(2) or ""
        hour = int(m.group(3))
        minute = int(m.group(4)) if m.group(4) else 0
        message = (m.group(6) or "").strip() or "到时候啦～"

        if "下午" in period and hour < 12:
            hour += 12
        elif "晚上" in period and hour < 12:
            hour += 12

        trigger = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=day_offset)
        return {"trigger_at": trigger.timestamp(), "message": message, "repeat_daily": False, "repeat_weekly": []}

    # --- Pattern 6: "下周X X点 Y" ---
    m = re.match(r"下周\s*(周一|周二|周三|周四|周五|周六|周日|星期[一二三四五六日天]|礼拜[一二三四五六日天])\s*(\d{1,2})[点:：](\d{1,2})?\s*(?:分)?\s*(提醒我|叫我|喊我|关心我|主动关心我|主动找我|找我聊天|找我|记得)?\s*(.*)", text)
    if m:
        weekday_str = m.group(1)
        hour = int(m.group(2))
        minute = int(m.group(3)) if m.group(3) else 0
        message = (m.group(5) or "").strip() or "时间到啦～"

        target_wday = WEEKDAY_MAP.get(weekday_str, 0)
        now = datetime.now()
        days_ahead = target_wday - now.weekday()
        if days_ahead <= 0:
            days_ahead += 7
        trigger = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=days_ahead)
        return {"trigger_at": trigger.timestamp(), "message": message, "repeat_daily": False, "repeat_weekly": [target_wday]}

    # --- Pattern 7: "每周X X点 Y" ---
    m = re.match(r"每[周星期礼拜]\s*(周[一二三四五六日]|星期[一二三四五六日天]|礼拜[一二三四五六日天])\s*(\d{1,2})[点:：](\d{1,2})?\s*(?:分)?\s*(提醒我|叫我|喊我|关心我|主动关心我|主动找我|找我聊天|找我|记得)?\s*(.*)", text)
    if m:
        weekday_str = m.group(1)
        hour = int(m.group(2))
        minute = int(m.group(3)) if m.group(3) else 0
        message = (m.group(5) or "").strip() or "时间到啦～"

        target_wday = WEEKDAY_MAP.get(weekday_str, 0)
        now = datetime.now()
        days_ahead = target_wday - now.weekday()
        if days_ahead <= 0:
            days_ahead += 7
        trigger = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=days_ahead)
        return {"trigger_at": trigger.timestamp(), "message": message, "repeat_daily": False, "repeat_weekly": [target_wday]}

    # --- No scheduling intent detected ---
    return None
