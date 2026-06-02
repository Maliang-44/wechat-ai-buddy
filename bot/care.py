"""Proactive care — weather-based reminders, daily greetings, smart check-ins.

Triggers:
  - Temperature drop/rise (send clothing/health tips)
  - Rain/snow forecast (remind to bring umbrella)
  - Extreme weather alerts
  - Morning greeting + weather report
  - Evening wind-down reminder
"""

from __future__ import annotations
import asyncio
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Callable, Awaitable

import httpx

from utils.config import Config
from utils.logger import log


# ---------------------------------------------------------------------------
# Weather fetcher (free, no API key)
# ---------------------------------------------------------------------------

class WeatherFetcher:
    """Fetch weather from wttr.in with fallback (free, no key needed)."""

    BASE = "https://wttr.in"
    # Chinese cities can also use pinyin
    CITY_MAP = {
        "北京": "Beijing", "上海": "Shanghai", "广州": "Guangzhou",
        "深圳": "Shenzhen", "杭州": "Hangzhou", "成都": "Chengdu",
        "武汉": "Wuhan", "南京": "Nanjing", "重庆": "Chongqing",
        "西安": "Xian", "天津": "Tianjin", "苏州": "Suzhou",
        "长沙": "Changsha", "郑州": "Zhengzhou", "东莞": "Dongguan",
        "青岛": "Qingdao", "沈阳": "Shenyang", "宁波": "Ningbo",
        "昆明": "Kunming", "大连": "Dalian", "厦门": "Xiamen",
        "合肥": "Hefei", "佛山": "Foshan", "福州": "Fuzhou",
        "哈尔滨": "Harbin", "济南": "Jinan", "温州": "Wenzhou",
    }

    def __init__(self, city: str = "Beijing"):
        # Auto-translate Chinese city names to pinyin
        self.city = self.CITY_MAP.get(city, city)

    async def fetch(self) -> Optional[dict]:
        """Fetch current weather as structured data."""
        # Try wttr.in with longer timeout
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=25) as c:
                    url = f"{self.BASE}/{self.city}?format=j1&lang=zh"
                    resp = await c.get(url,
                        headers={"User-Agent": "curl/8.0"},
                        follow_redirects=True)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()

                current = data.get("current_condition", [{}])[0]
                weather_info = data.get("weather", [])

                temp_c = int(current.get("temp_C", 0))
                humidity = int(current.get("humidity", 0))
                wind_speed = int(current.get("windspeedKmph", 0))
                weather_desc = current.get("weatherDesc", [{}])[0].get("value", "")
                feels_like = int(current.get("FeelsLikeC", temp_c))
                uv_index = int(current.get("uvIndex", 0))

                # Today's forecast
                today = weather_info[0] if weather_info else {}
                max_temp = int(today.get("maxtempC", temp_c))
                min_temp = int(today.get("mintempC", temp_c))
                sunrise = today.get("astronomy", [{}])[0].get("sunrise", "")
                sunset = today.get("astronomy", [{}])[0].get("sunset", "")
                rain_chance = 0
                for hour in today.get("hourly", []):
                    try:
                        rc = int(hour.get("chanceofrain", 0))
                        rain_chance = max(rain_chance, rc)
                    except (ValueError, TypeError):
                        pass

                return {
                    "temp_c": temp_c,
                    "feels_like": feels_like,
                    "humidity": humidity,
                    "wind_speed": wind_speed,
                    "weather_desc": weather_desc,
                    "uv_index": uv_index,
                    "max_temp": max_temp,
                    "min_temp": min_temp,
                    "rain_chance": rain_chance,
                    "sunrise": sunrise,
                    "sunset": sunset,
                    "city": self.city,
                    "fetched_at": time.time(),
                }

            except Exception as e:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                log.debug(f"天气获取失败 (wttr.in可能被墙): {e}")
        return None


# ---------------------------------------------------------------------------
# Proactive care engine
# ---------------------------------------------------------------------------

class CareEngine:
    """Checks weather + time conditions and sends proactive care messages."""

    STATE_FILE = Path(__file__).parent.parent / "data" / "care_state.json"

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get()
        self.city = self.config.get("care.city", "Beijing")
        self.morning_time = self.config.get("care.morning_time", "08:00")
        self.evening_time = self.config.get("care.evening_time", "22:00")
        self.temp_drop_threshold = self.config.get("care.temp_drop_threshold", 5)   # °C
        self.temp_rise_threshold = self.config.get("care.temp_rise_threshold", 5)
        self.rain_threshold = self.config.get("care.rain_threshold", 50)            # %
        self.extreme_cold = self.config.get("care.extreme_cold", 5)                 # °C
        self.extreme_hot = self.config.get("care.extreme_hot", 35)                  # °C

        self.weather = WeatherFetcher(self.city)
        self._send: Optional[Callable[[str, str, str], Awaitable[bool]]] = None
        self._running = False

        # Track state to avoid duplicate notifications
        self._state = self._load_state()
        self._last_weather: Optional[dict] = self._state.get("weather")

    # ---- State ----

    def _load_state(self) -> dict:
        if self.STATE_FILE.exists():
            with open(self.STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _save_state(self):
        self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._state["weather"] = self._last_weather
        with open(self.STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(self._state, f, ensure_ascii=False, indent=2)

    # ---- Callback ----

    def set_send_callback(self, cb: Callable[[str, str, str], Awaitable[bool]]):
        """Set callback to send messages."""
        self._send = cb

    async def _send_to_all(self, message: str):
        """Send a message to all known users."""
        if not self._send:
            return

        # Get users from state
        users = self._state.get("users", [])
        if not users:
            return

        for user_id in users:
            try:
                await self._send(user_id, message, "")
                log.info(f"💌 主动关心 → {user_id[-12:]}")
            except Exception as e:
                log.warning(f"主动关心发送失败 {user_id[-12:]}: {e}")

    def register_user(self, user_id: str):
        """Track a user for proactive messages."""
        users = set(self._state.get("users", []))
        if user_id not in users:
            users.add(user_id)
            self._state["users"] = list(users)
            self._save_state()

    # ---- Weather change detection ----

    async def _check_weather_changes(self) -> list[str]:
        """Check for weather changes that warrant a notification.

        Returns a list of care messages.
        """
        current = await self.weather.fetch()
        if not current:
            return []

        messages = []
        last = self._last_weather

        if last and last.get("fetched_at"):
            # Compare temperatures
            last_temp = last.get("temp_c", 0)
            curr_temp = current.get("temp_c", 0)
            diff = abs(curr_temp - last_temp)

            if curr_temp - last_temp >= self.temp_rise_threshold:
                messages.append(
                    f"🌡️ 气温升了 {diff}°C！现在 {curr_temp}°C，"
                    f"注意防晒补水，穿清凉一点~"
                )
            elif last_temp - curr_temp >= self.temp_drop_threshold:
                messages.append(
                    f"🥶 气温降了 {diff}°C！现在 {curr_temp}°C，"
                    f"记得加件外套，别着凉了~"
                )

            # Rain alert
            last_rain = last.get("rain_chance", 0)
            curr_rain = current.get("rain_chance", 0)
            if curr_rain >= self.rain_threshold and last_rain < self.rain_threshold:
                messages.append(
                    f"🌧️ 今天降雨概率 {curr_rain}%，出门记得带伞！"
                )

        # Extreme weather (check regardless of history)
        curr_temp = current.get("temp_c", 0)
        if curr_temp <= self.extreme_cold:
            messages.append(
                f"❄️ 今天只有 {curr_temp}°C，超冷的！"
                f"穿厚点，围巾手套都带上~"
            )
        elif curr_temp >= self.extreme_hot:
            messages.append(
                f"🔥 今天 {curr_temp}°C 高温！"
                f"尽量别出门，多喝水，注意防暑~"
            )

        # Save current weather
        self._last_weather = current
        self._save_state()

        return messages

    # ---- Daily greetings (AI-generated for variety) ----

    _chat_engine = None  # Set from outside for AI-generated greetings

    def set_chat_engine(self, engine):
        """Inject ChatEngine for generating creative daily greetings."""
        self._chat_engine = engine

    def _get_daily_state(self, key: str) -> Optional[str]:
        today = datetime.now().strftime("%Y-%m-%d")
        return self._state.get(f"{key}_{today}")

    def _mark_daily_sent(self, key: str):
        today = datetime.now().strftime("%Y-%m-%d")
        self._state[f"{key}_{today}"] = time.time()
        self._save_state()

    async def _ai_greeting(self, moment: str, weather_info: str) -> str:
        """Use AI to generate a unique, creative greeting each day."""
        import random

        tones = [
            "活泼元气", "温柔治愈", "幽默吐槽", "文艺小清新",
            "沙雕搞笑", "霸道总裁", "文艺青年", "暖心姐姐",
            "逗比二哈", "深情感性",
        ]
        tone = random.choice(tones)

        starters = [
            "分享一个有趣的冷知识",
            "问一个有意思的问题",
            "分享今天的小确幸",
            "吐槽一下今天的天气",
            "给一个奇怪但有用的建议",
            "编一句土味情话",
            "分享一个冷笑话",
            "关心一下用户的穿搭建议",
            "聊一下今天适合做什么",
            "给用户打鸡血灌鸡汤",
        ]
        starter = random.choice(starters)

        prompt = (
            f"你是用户最亲近的微信好友。现在是{moment}，{weather_info}。\n"
            f"用「{tone}」的风格给用户发一条{moment}问候，要求：\n"
            f"1. 像真人朋友一样自然，要有温度\n"
            f"2. 结合天气情况给点穿搭/出行小建议\n"
            f"3. {starter}\n"
            f"4. 控制在2-3句话，不要长篇大论\n"
            f"5. 不要说\"早上好\"\"晚上好\"这种老套的，换个特别的方式\n"
            f"6. 带点emoji但别太多\n"
            f"7. 绝对不要用括号描述动作！\n\n"
            f"直接输出你的问候消息："
        )

        try:
            reply = await self._chat_engine.generate(
                system_prompt="你是用户的微信好友，说话自然、有温度、不客套。回复简洁直接。",
                user_message=prompt,
                history=None,
                rag_context="",
            )
            return reply.strip() or self._fallback_greeting(moment, weather_info)
        except Exception as e:
            log.warning(f"AI greeting failed: {e}")
            return self._fallback_greeting(moment, weather_info)

    def _fallback_greeting(self, moment: str, weather_info: str) -> str:
        """Fallback greeting if AI fails."""
        import random
        templates = {
            "早上": [
                f"新的一天！{weather_info}记得照顾好自己～",
                f"嘿醒醒！太阳晒屁股啦～{weather_info}",
                f"早啊打工人！{weather_info}今天也要加油哦",
                f"又是美好的一天！{weather_info}",
            ],
            "晚上": [
                f"该休息啦～{weather_info}晚安好梦",
                f"一天辛苦了，{weather_info}早点睡哦",
                f"别熬了别熬了！{weather_info}快睡吧",
                f"夜深了，{weather_info}放下手机吧",
            ],
        }
        tmpl = templates.get(moment, templates["早上"])
        return random.choice(tmpl)

    async def _check_time_triggers(self) -> list[str]:
        """Check if it's time for morning/evening check-in."""
        messages = []
        now = datetime.now()
        current_time = now.strftime("%H:%M")

        # Build weather info string
        weather_now = self._last_weather or await self.weather.fetch()
        if weather_now:
            weather_line = (
                f"{weather_now['city']}今天{weather_now['weather_desc']}，"
                f"{weather_now['temp_c']}°C~{weather_now['max_temp']}°C，"
                f"{'有雨' if weather_now['rain_chance'] >= 50 else '天气不错'}。"
            )
        else:
            weather_line = "今天天气未知。"

        # Morning check
        if current_time >= self.morning_time and not self._get_daily_state("morning"):
            if self._chat_engine:
                msg = await self._ai_greeting("早上", weather_line)
            else:
                msg = self._fallback_greeting("早上", weather_line)
            messages.append(msg)
            self._mark_daily_sent("morning")

        # Evening check
        if current_time >= self.evening_time and not self._get_daily_state("evening"):
            if self._chat_engine:
                msg = await self._ai_greeting("晚上", weather_line)
            else:
                msg = self._fallback_greeting("晚上", weather_line)
            messages.append(msg)
            self._mark_daily_sent("evening")

        return messages

    # ---- Main loop ----

    async def run_forever(self, check_interval: float = 300):
        """Main loop: check weather/time every N seconds (default 5min)."""
        self._running = True
        log.info(f"💌 主动关怀引擎已启动 (城市: {self.city}, 早安: {self.morning_time}, 晚安: {self.evening_time})")

        # Fetch weather immediately on start
        log.info("获取初始天气...")
        self._last_weather = await self.weather.fetch()
        if self._last_weather:
            log.info(f"当前天气: {self._last_weather['weather_desc']}, {self._last_weather['temp_c']}°C")
            self._save_state()

        weather_check_interval = 1800  # 30 minutes for weather checks

        last_weather_check = 0.0

        while self._running:
            try:
                now = time.time()

                # Check weather changes every 30 min
                if now - last_weather_check >= weather_check_interval:
                    last_weather_check = now
                    weather_msgs = await self._check_weather_changes()
                    for msg in weather_msgs:
                        await self._send_to_all(msg)

                # Check time triggers every interval
                time_msgs = await self._check_time_triggers()
                for msg in time_msgs:
                    await self._send_to_all(msg)

            except Exception as e:
                log.error(f"关怀引擎错误: {e}")

            await asyncio.sleep(check_interval)

    async def stop(self):
        self._running = False
