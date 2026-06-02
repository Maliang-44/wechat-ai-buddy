"""iLink Bot API client — handles WeChat login, message polling, and sending."""

from __future__ import annotations
import asyncio
import base64
import json
import os
import random
import struct
import time
import httpx
from typing import Optional, Callable, Awaitable
from dataclasses import dataclass, field
from pathlib import Path

import qrcode as qrcode_lib
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from utils.config import Config
from utils.logger import log

# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class BotState:
    """Current bot session state, persisted to disk."""

    bot_token: str = ""
    ilink_bot_id: str = ""
    ilink_user_id: str = ""
    base_url: str = ""
    qrcode: str = ""
    connected: bool = False
    connected_at: float = 0.0
    last_update_buf: str = ""
    typing_tickets: dict[str, str] = field(default_factory=dict)  # user_id -> ticket

    @property
    def remaining_seconds(self) -> float:
        if not self.connected_at:
            return 0
        elapsed = time.time() - self.connected_at
        return max(0, 24 * 3600 - elapsed)

    @property
    def remaining_hours(self) -> float:
        return self.remaining_seconds / 3600


@dataclass
class IncomingMessage:
    """Parsed incoming message from WeChat."""
    msg_id: str
    from_user_id: str     # e.g. "xxx@im.wechat"
    to_user_id: str       # the bot's ID
    text: str
    context_token: str
    raw: dict


# ---------------------------------------------------------------------------
# Helper: generate X-WECHAT-UIN header
# ---------------------------------------------------------------------------


def _random_uin() -> str:
    """Generate a random X-WECHAT-UIN value (base64 of random uint32)."""
    rand_uint32 = random.randint(0, 2**32 - 1)
    return base64.b64encode(struct.pack(">I", rand_uint32)).decode()


def _random_hex(length: int = 16) -> str:
    return os.urandom(length // 2).hex()


# ---------------------------------------------------------------------------
# iLink Client
# ---------------------------------------------------------------------------


class ILinkClient:
    """Async HTTP client for the WeChat iLink Bot API."""

    STATE_FILE = Path(__file__).parent.parent / "data" / "bot_state.json"

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get_instance()
        self.base_url = self.config.ilink_base_url
        self.state = BotState()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(40.0))
        self._running = False

        # Callbacks
        self.on_message: Optional[Callable[[IncomingMessage], Awaitable[None]]] = None
        self.on_state_change: Optional[Callable[[str], Awaitable[None]]] = None

    # ----- Auth headers -----

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "AuthorizationType": "ilink_bot_token",
            "X-WECHAT-UIN": _random_uin(),
            "Authorization": f"Bearer {self.state.bot_token}",
        }

    # ----- State persistence -----

    def save_state(self):
        self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "bot_token": self.state.bot_token,
            "ilink_bot_id": self.state.ilink_bot_id,
            "ilink_user_id": self.state.ilink_user_id,
            "base_url": self.state.base_url,
            "qrcode": self.state.qrcode,
            "connected_at": self.state.connected_at,
            "last_update_buf": self.state.last_update_buf,
            "typing_tickets": self.state.typing_tickets,
        }
        with open(self.STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_state(self) -> bool:
        if not self.STATE_FILE.exists():
            return False
        with open(self.STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.state.bot_token = data.get("bot_token", "")
        self.state.ilink_bot_id = data.get("ilink_bot_id", "")
        self.state.ilink_user_id = data.get("ilink_user_id", "")
        self.state.base_url = data.get("base_url", self.base_url)
        self.state.qrcode = data.get("qrcode", "")
        self.state.connected_at = data.get("connected_at", 0.0)
        self.state.last_update_buf = data.get("last_update_buf", "")
        self.state.typing_tickets = data.get("typing_tickets", {})

        # Check if token might still be valid
        if self.state.bot_token and self.state.remaining_seconds > 60:
            self.state.connected = True
            log.info(f"Loaded saved session, ~{self.state.remaining_hours:.1f}h remaining")
            return True

        log.info("Saved session expired or not found, need to re-login")
        return False

    # ----- Login flow -----

    async def get_qrcode(self) -> tuple[str, str]:
        """Get QR code for WeChat scan. Returns (qrcode_token, qrcode_img_base64)."""
        url = f"{self.base_url}/ilink/bot/get_bot_qrcode?bot_type=3"
        resp = await self._http.get(url)
        data = resp.json()
        if data.get("ret") != 0:
            raise RuntimeError(f"Failed to get QR code: {data}")
        qrcode = data["qrcode"]
        img = data.get("qrcode_img_content", "")
        self.state.qrcode = qrcode
        return qrcode, img

    async def wait_for_scan(self, qrcode: str, timeout: float = 300) -> bool:
        """Poll until user scans QR code. Returns True on success."""
        deadline = time.time() + timeout
        last_status = ""

        while time.time() < deadline:
            url = f"{self.base_url}/ilink/bot/get_qrcode_status?qrcode={qrcode}"
            try:
                resp = await self._http.get(url)
                data = resp.json()
            except Exception as e:
                log.warning(f"QR status poll error: {e}")
                await asyncio.sleep(2)
                continue

            status = data.get("status", data.get("qrcode_status", ""))
            if status != last_status:
                log.info(f"QR status: {status}")
                last_status = status

            if status == "confirmed":
                self.state.bot_token = data.get("bot_token", "")
                self.state.ilink_bot_id = data.get("ilink_bot_id", "")
                self.state.ilink_user_id = data.get("ilink_user_id", "")
                self.state.base_url = data.get("baseurl", self.base_url)
                self.state.connected = True
                self.state.connected_at = time.time()
                self.state.last_update_buf = ""
                self.save_state()
                log.info(f"Login successful! Bot ID: {self.state.ilink_bot_id}")
                return True
            elif status in ("expired", "cancelled", "timeout"):
                log.error(f"QR code {status}")
                return False

            await asyncio.sleep(2)

        log.error("QR scan timeout")
        return False

    async def login(self) -> bool:
        """Full login flow: get QR code, wait for scan. Returns True on success."""
        if self.load_state():
            return True

        try:
            qrcode, img_data = await self.get_qrcode()
        except Exception as e:
            log.error(f"Cannot get QR code: {e}")
            return False

        # Generate and save QR code image
        img_path = Path(__file__).parent.parent / "data" / "qrcode.png"
        img_path.parent.mkdir(parents=True, exist_ok=True)

        if img_data:
            if img_data.startswith("http"):
                # It's a URL — generate QR code from it
                log.info(f"微信登录链接: {img_data}")
                img = qrcode_lib.make(img_data)
                img.save(str(img_path))
                log.info(f"二维码已保存: {img_path}")
            else:
                # It's base64-encoded image data
                with open(img_path, "wb") as f:
                    f.write(base64.b64decode(img_data))
                log.info(f"二维码已保存: {img_path}")

        log.info("请用微信扫描二维码")
        return await self.wait_for_scan(qrcode)

    # ----- Message polling -----

    async def get_updates(self) -> list[dict]:
        """Long-poll for new messages (blocks up to 35s)."""
        try:
            resp = await self._http.post(
                f"{self.base_url}/ilink/bot/getupdates",
                headers=self._auth_headers(),
                json={"get_updates_buf": self.state.last_update_buf},
            )
            data = resp.json()

            if data.get("ret") != 0 and data.get("ret") is not None:
                log.warning(f"getupdates returned ret={data.get('ret')}: {data}")
                if data.get("ret") in (401, 403):
                    # Token expired
                    self.state.connected = False
                    return []

            # Update cursor
            new_buf = data.get("get_updates_buf", "")
            if new_buf:
                self.state.last_update_buf = new_buf
                self.save_state()

            return data.get("msgs", []) or []
        except httpx.TimeoutException:
            return []
        except Exception as e:
            log.error(f"getupdates error: {e}")
            await asyncio.sleep(3)
            return []

    def parse_message(self, raw_msg: dict) -> Optional[IncomingMessage]:
        """Parse raw iLink message into IncomingMessage."""
        try:
            log.debug(f"Raw incoming message: {json.dumps(raw_msg, ensure_ascii=False)[:500]}")
            msg = raw_msg.get("msg", raw_msg)

            # Extract user ID
            from_user = msg.get("from_user_id", "")
            to_user = msg.get("to_user_id", "")

            # Extract text from item_list
            items = msg.get("item_list", [])
            text = ""
            for item in items:
                if item.get("type") == 1:
                    text += item.get("text_item", {}).get("text", "")
                elif item.get("type") == 2:
                    text += "[图片]"
                elif item.get("type") == 3:
                    text += "[语音]"
                elif item.get("type") == 4:
                    text += "[文件]"
                elif item.get("type") == 5:
                    text += "[视频]"

            if not text.strip():
                return None

            return IncomingMessage(
                msg_id=str(msg.get("client_id", raw_msg.get("client_id", ""))),
                from_user_id=from_user,
                to_user_id=to_user,
                text=text.strip(),
                context_token=msg.get("context_token", raw_msg.get("context_token", "")),
                raw=raw_msg,
            )
        except Exception as e:
            log.error(f"Failed to parse message: {e}")
            return None

    # ----- Sending messages -----

    async def get_typing_ticket(self, user_id: str) -> str:
        """Get a typing ticket for a user (cached per 24h)."""
        if user_id in self.state.typing_tickets:
            return self.state.typing_tickets[user_id]

        try:
            resp = await self._http.post(
                f"{self.base_url}/ilink/bot/getconfig",
                headers=self._auth_headers(),
                json={},
            )
            data = resp.json()
            ticket = data.get("typing_ticket", "")
            if ticket:
                self.state.typing_tickets[user_id] = ticket
                self.save_state()
            return ticket
        except Exception as e:
            log.warning(f"Failed to get typing ticket: {e}")
            return ""

    async def send_typing(self, user_id: str, show: bool = True):
        """Show or hide 'typing...' indicator."""
        ticket = await self.get_typing_ticket(user_id)
        if not ticket:
            return

        try:
            await self._http.post(
                f"{self.base_url}/ilink/bot/sendtyping",
                headers=self._auth_headers(),
                json={
                    "to_user_id": user_id,
                    "typing_ticket": ticket,
                    "status": 1 if show else 2,
                },
            )
        except Exception:
            pass  # Non-critical

    async def send_message(self, to_user_id: str, text: str, context_token: str = "") -> bool:
        """Send a text message to a user. Returns True on success."""
        try:
            body = {
                "msg": {
                    "from_user_id": "",
                    "to_user_id": to_user_id,
                    "client_id": f"openclaw-weixin-{_random_hex()}",
                    "message_type": 2,
                    "message_state": 2,
                    "context_token": context_token,
                    "item_list": [
                        {"type": 1, "text_item": {"text": text}}
                    ],
                },
                "base_info": {"channel_version": "1.0.2"},
            }

            resp = await self._http.post(
                f"{self.base_url}/ilink/bot/sendmessage",
                headers=self._auth_headers(),
                json=body,
            )

            # API may return empty body on success
            if resp.status_code == 200:
                try:
                    data = resp.json()
                    ret = data.get("ret")
                    if ret is not None and ret != 0:
                        log.warning(f"sendmessage failed: ret={ret}, data={data}")
                        return False
                except Exception:
                    pass  # Empty or non-JSON body on 200 = success
                return True

            log.warning(f"sendmessage HTTP {resp.status_code}: {resp.text[:200]}")
            return False
        except Exception as e:
            log.error(f"sendmessage error: {e}")
            return False

    # ----- Image sending (stickers / memes) -----

    async def send_image(self, to_user_id: str, image_path: str, context_token: str = "") -> bool:
        """Send an image sticker/meme. Handles AES encrypt + CDN upload automatically.

        Steps:
          1. Read image file
          2. Get CDN upload URL from iLink
          3. AES-128-ECB encrypt the image
          4. Upload to CDN
          5. Send image_item message
        """
        try:
            # Step 1: Read image
            with open(image_path, "rb") as f:
                image_data = f.read()

            # Step 2: Get upload URL
            upload_resp = await self._http.post(
                f"{self.base_url}/ilink/bot/getuploadurl",
                headers=self._auth_headers(),
                json={},
            )
            upload_info = upload_resp.json()
            ret = upload_info.get("ret")
            if ret != 0:
                # ret=-2 means upload not supported for this bot type
                if ret == -2:
                    log.debug(f"图片上传不支持 (ret=-2)，跳过")
                else:
                    log.warning(f"getuploadurl failed: {upload_info}")
                return False

            upload_url = upload_info.get("upload_full_url", "")
            if not upload_url:
                log.warning("No upload_full_url in response")
                return False

            # Step 3: AES-128-ECB encrypt
            aes_key_raw = os.urandom(16)
            cipher = AES.new(aes_key_raw, AES.MODE_ECB)
            encrypted_data = cipher.encrypt(pad(image_data, AES.BLOCK_SIZE))

            # Encode aes_key as base64(hex_string) — critical!
            aes_key_b64 = base64.b64encode(aes_key_raw.hex().encode("ascii")).decode()

            # Step 4: Upload to CDN
            cdn_resp = await self._http.post(
                upload_url,
                content=encrypted_data,
                headers={"Content-Type": "application/octet-stream"},
            )
            if cdn_resp.status_code not in (200, 201, 204):
                log.warning(f"CDN upload failed: HTTP {cdn_resp.status_code}")
                return False

            # Get encrypted query param from response header
            encrypt_query_param = cdn_resp.headers.get("x-encrypted-param", "")

            # Step 5: Send image message
            mid_size = len(image_data)
            body = {
                "msg": {
                    "from_user_id": "",
                    "to_user_id": to_user_id,
                    "client_id": f"openclaw-weixin-{_random_hex()}",
                    "message_type": 2,
                    "message_state": 2,
                    "context_token": context_token,
                    "item_list": [{
                        "type": 2,
                        "image_item": {
                            "media": {
                                "encrypt_query_param": encrypt_query_param,
                                "aes_key": aes_key_b64,
                                "encrypt_type": 1,
                            },
                            "mid_size": mid_size,
                        },
                    }],
                },
                "base_info": {"channel_version": "1.0.2"},
            }

            resp = await self._http.post(
                f"{self.base_url}/ilink/bot/sendmessage",
                headers=self._auth_headers(),
                json=body,
            )

            if resp.status_code == 200:
                try:
                    data = resp.json()
                    ret = data.get("ret")
                    if ret is not None and ret != 0:
                        log.warning(f"send image failed: ret={ret}")
                        return False
                except Exception:
                    pass
                return True

            log.warning(f"send image HTTP {resp.status_code}")
            return False

        except Exception as e:
            log.error(f"send_image error: {e}")
            return False

    # ----- Main poll loop -----

    async def run_forever(self):
        """Main loop: poll for messages forever."""
        self._running = True
        log.info("Bot started. Polling for messages...")

        consecutive_errors = 0

        while self._running:
            try:
                raw_msgs = await self.get_updates()

                if raw_msgs:
                    consecutive_errors = 0
                    for raw in raw_msgs:
                        msg = self.parse_message(raw)
                        if msg and self.on_message:
                            try:
                                await self.on_message(msg)
                            except Exception as e:
                                import traceback
                                log.error(f"Message handler error: {e}\n{traceback.format_exc()}")
                else:
                    # No messages this poll cycle (normal)
                    pass

            except Exception as e:
                consecutive_errors += 1
                log.error(f"Poll error (#{consecutive_errors}): {e}")
                if consecutive_errors > 10:
                    log.critical("Too many consecutive errors, stopping")
                    break
                await asyncio.sleep(min(30, consecutive_errors * 3))

        log.info("Bot stopped.")

    async def stop(self):
        """Stop the bot."""
        self._running = False
        await self._http.aclose()

    # ----- Reconnect -----

    async def reconnect(self) -> bool:
        """Reconnect to refresh the 24h token."""
        log.info("Reconnecting...")
        await self.stop()

        # Reset state
        self.state = BotState()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(40.0))

        return await self.login()
