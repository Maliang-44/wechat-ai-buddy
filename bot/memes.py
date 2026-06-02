"""Meme/sticker library — AI can send image stickers in chat.

Supports:
  - Built-in generated stickers (emoji + text, multiple styles)
  - Custom uploaded stickers via web panel
  - {meme:name} syntax for static images
  - {gif:name} syntax for animated GIFs
"""

from __future__ import annotations
import json
import os
import random
from pathlib import Path
from typing import Optional

from utils.logger import log

# ---------------------------------------------------------------------------
# Built-in sticker catalog — richer multi-style designs
# ---------------------------------------------------------------------------

STICKER_SPECS = {
    # === Style 1: Bold emoji + expression text ===
    "haha":     ("😂", "哈哈", ["#FFEAA7", "#FDCB6E", "#FFD93D", "#FFC107"]),
    "xswl":     ("🤣", "笑死", ["#FFEAA7", "#FAB1A0", "#FFD93D", "#E17055"]),
    "cry":      ("😭", "泪目", ["#81ECEC", "#74B9FF", "#A29BFE", "#6C5CE7"]),
    "sad":      ("😢", "难过", ["#DFE6E9", "#B2BEC3", "#74B9FF", "#636E72"]),
    "shock":    ("😱", "震惊", ["#FAB1A0", "#E17055", "#D63031", "#FF7675"]),
    "angry":    ("😤", "气死", ["#FF7675", "#D63031", "#E17055", "#FF6B6B"]),
    "love":     ("❤️", "爱你", ["#F8BBD0", "#FD79A8", "#E84393", "#FF7675"]),
    "yeah":     ("🎉", "Nice", ["#A29BFE", "#6C5CE7", "#00B894", "#FFD93D"]),
    "zan":      ("👍", "牛逼", ["#55EFC4", "#00B894", "#00CEC9", "#0984E3"]),
    "clap":     ("👏", "鼓掌", ["#FDCB6E", "#FFEAA7", "#E17055", "#FFD93D"]),
    "sleep":    ("😴", "困了", ["#B2BEC3", "#636E72", "#2D3436", "#DFE6E9"]),
    "facepalm": ("🤦", "无语", ["#DFE6E9", "#B2BEC3", "#636E72", "#74B9FF"]),
    "think":    ("🤔", "思考", ["#A29BFE", "#6C5CE7", "#74B9FF", "#B2BEC3"]),
    "hug":      ("🫂", "抱抱", ["#F8BBD0", "#E84393", "#FD79A8", "#FFD93D"]),
    "doge":     ("🐶", "狗头", ["#FDCB6E", "#E17055", "#FFD93D", "#00B894"]),
    "cat":      ("🐱", "喵", ["#FDCB6E", "#FFD93D", "#E17055", "#A29BFE"]),
    "bye":      ("👋", "拜拜", ["#74B9FF", "#A29BFE", "#6C5CE7", "#B2BEC3"]),
    "fight":    ("💪", "加油", ["#E17055", "#FF6B6B", "#D63031", "#FDCB6E"]),
    "popcorn":  ("🍿", "吃瓜", ["#FDCB6E", "#FFD93D", "#E17055", "#00B894"]),
    "dance":    ("💃", "跳舞", ["#E84393", "#6C5CE7", "#00B894", "#FFD93D"]),
    "thanks":   ("🙏", "感谢", ["#00B894", "#00CEC9", "#74B9FF", "#A29BFE"]),

    # === Style 2: Reaction faces (combos) ===
    "heixian":  ("😅💦", "汗", ["#DFE6E9", "#FDCB6E", "#B2BEC3"]),
    "daku":     ("😭💧", "爆哭", ["#74B9FF", "#A29BFE", "#6C5CE7"]),
    "shengqi":  ("💢😠", "怒", ["#FF7675", "#D63031", "#E17055"]),
    "kaixin":   ("🥳✨", "开心", ["#FFD93D", "#00B894", "#6C5CE7"]),
    "meng":     ("🥺✨", "委屈", ["#FDCB6E", "#F8BBD0", "#A29BFE"]),
    "bishi":    ("🙄💅", "嫌弃", ["#FDCB6E", "#E84393", "#B2BEC3"]),
    "jingdai":  ("😳💦", "惊呆", ["#74B9FF", "#A29BFE", "#E17055"]),
    "cixiang":  ("😊🌸", "慈祥", ["#FFEAA7", "#F8BBD0", "#FFD93D"]),
    "weixiao":  ("🙂🔪", "微笑", ["#FDCB6E", "#FF7675", "#DFE6E9"]),
    "toukan":   ("👀💦", "偷看", ["#A29BFE", "#6C5CE7", "#74B9FF"]),

    # === Style 3: Big emoji-only (no text) ===
    "big_lol":  ("🤣", "", ["#FFD93D", "#FDCB6E", "#E17055", "#00B894"]),
    "big_cry":  ("😭", "", ["#74B9FF", "#A29BFE", "#6C5CE7", "#0984E3"]),
    "big_fire": ("🔥", "", ["#E17055", "#D63031", "#FF6B6B", "#FDCB6E"]),
    "big_100":  ("💯", "", ["#00B894", "#00CEC9", "#55EFC4", "#6C5CE7"]),
    "big_star": ("⭐", "", ["#FFD93D", "#FDCB6E", "#FFEAA7", "#E17055"]),
    "big_skull":("💀", "", ["#2D3436", "#636E72", "#B2BEC3", "#DFE6E9"]),
}

# Keyword → sticker mapping
PHRASE_TO_STICKER = {
    "哈哈": "haha", "笑死": "xswl", "hhh": "haha", "233": "haha",
    "卧槽": "shock", "wc": "shock", "草": "facepalm",
    "哭": "cry", "泪": "cry", "呜呜": "daku",
    "委屈": "meng", "难过": "sad",
    "气": "angry", "烦": "shengqi", "生气": "angry",
    "爱你": "love", "抱抱": "hug", "亲": "love", "❤": "love",
    "惊": "jingdai", "震惊": "shock",
    "nb": "zan", "牛逼": "zan", "牛": "zan", "赞": "zan",
    "无语": "facepalm", "…": "facepalm", "…": "facepalm",
    "？": "facepalm", "？？": "facepalm",
    "加": "fight", "冲": "fight", "加油": "fight",
    "晚安": "sleep", "睡": "sleep", "困": "sleep",
    "拜": "bye", "88": "bye", "再见": "bye",
    "吃瓜": "popcorn", "八卦": "popcorn", "看戏": "popcorn",
    "猫": "cat", "猫咪": "cat", "喵": "cat",
    "狗": "doge", "狗头": "doge",
    "谢": "thanks", "谢谢": "thanks",
    "鼓掌": "clap", "好": "zan",
}


class MemeManager:
    """Generates stickers locally + manages custom uploaded stickers."""

    MEME_DIR = Path(__file__).parent.parent / "data" / "memes"
    CUSTOM_DIR = MEME_DIR / "custom"
    CUSTOM_MAP_FILE = MEME_DIR / "custom_map.json"

    def __init__(self):
        self.MEME_DIR.mkdir(parents=True, exist_ok=True)
        self.CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
        self._custom_map = self._load_custom()
        self._ensure_stickers()

    def _load_custom(self) -> dict:
        if self.CUSTOM_MAP_FILE.exists():
            return json.loads(self.CUSTOM_MAP_FILE.read_text(encoding="utf-8"))
        return {}

    def _save_custom(self):
        self.CUSTOM_MAP_FILE.write_text(json.dumps(self._custom_map, ensure_ascii=False, indent=2))

    # ---- Generate built-in stickers ----

    def _ensure_stickers(self):
        """Generate all built-in sticker images."""
        for key, (emoji, label, colors) in STICKER_SPECS.items():
            path = self.MEME_DIR / f"{key}.png"
            if not path.exists():
                try:
                    self._generate_sticker(path, emoji, label, colors)
                except Exception as e:
                    log.warning(f"Generate sticker {key} failed: {e}")

    def _generate_sticker(self, path: Path, emoji: str, label: str, colors: list[str]):
        """Generate a sticker image that looks like a real WeChat sticker."""
        from PIL import Image, ImageDraw, ImageFont
        import os as _os

        size = 400
        img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
        draw = ImageDraw.Draw(img)
        cx, cy = size // 2, size // 2

        # Pick 3 colors for gradient-ish background
        c1 = self._hex_to_rgba(colors[0])
        c2 = self._hex_to_rgba(colors[1 % len(colors)])
        c3 = self._hex_to_rgba(colors[2 % len(colors)])

        # Draw layered circles for a fun background
        r1 = size // 2 - 8
        r2 = size // 2 - 40
        r3 = size // 2 - 75
        draw.ellipse([cx - r1, cy - r1, cx + r1, cy + r1], fill=c1)
        draw.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=c2)
        draw.ellipse([cx - r3, cy - r3, cx + r3, cy + r3], fill=c3)

        # Emoji — find a system font
        font = None
        for fp in [
            "C:/Windows/Fonts/seguiemj.ttf",
            "C:/Windows/Fonts/segui.ttf",
            "C:/Windows/Fonts/msyh.ttf",
            "/System/Library/Fonts/Apple Color Emoji.ttc",
        ]:
            if _os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, 130)
                    break
                except Exception:
                    continue

        if font:
            bbox = draw.textbbox((0, 0), emoji, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.text((cx - tw // 2, cy - th // 2 - 15), emoji, font=font, embedded_color=True)
        else:
            draw.text((cx - 65, cy - 80), emoji, font=None)

        # Label below emoji
        if label:
            label_font = None
            for fp in ["C:/Windows/Fonts/msyh.ttf", "C:/Windows/Fonts/simhei.ttf"]:
                if _os.path.exists(fp):
                    try:
                        label_font = ImageFont.truetype(fp, 42)
                        break
                    except Exception:
                        continue

            if label_font:
                bbox = draw.textbbox((0, 0), label, font=label_font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                # White text with dark shadow
                sx, sy = cx - tw // 2, cy + 60
                draw.text((sx + 2, sy + 2), label, fill=(0, 0, 0, 80), font=label_font)
                draw.text((sx, sy), label, fill=(255, 255, 255, 255), font=label_font)

        img.save(path, "PNG")

    @staticmethod
    def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple:
        r = int(hex_color[1:3], 16)
        g = int(hex_color[3:5], 16)
        b = int(hex_color[5:7], 16)
        return (r, g, b, alpha)

    # ---- Custom sticker upload ----

    def add_custom(self, keyword: str, image_data: bytes) -> bool:
        """Add a custom sticker image. Returns True if successful."""
        try:
            path = self.CUSTOM_DIR / f"{keyword}.png"
            from PIL import Image
            img = Image.open(__import__('io').BytesIO(image_data))
            img = img.convert("RGBA").resize((400, 400))
            img.save(path, "PNG")
            self._custom_map[keyword] = str(path)
            self._save_custom()
            log.info(f"Custom sticker '{keyword}' added")
            return True
        except Exception as e:
            log.error(f"Failed to add custom sticker: {e}")
            return False

    def remove_custom(self, keyword: str) -> bool:
        if keyword not in self._custom_map:
            return False
        path = Path(self._custom_map.pop(keyword))
        if path.exists():
            path.unlink()
        self._save_custom()
        return True

    def list_custom(self) -> list[str]:
        return sorted(self._custom_map.keys())

    # ---- Lookup ----

    def get_meme_path(self, keyword: str) -> Optional[Path]:
        """Find a sticker by keyword. Checks: direct → custom → phrase map → aliases."""
        key = keyword.strip().lower()

        # Direct built-in
        if key in STICKER_SPECS:
            path = self.MEME_DIR / f"{key}.png"
            if path.exists():
                return path

        # Custom uploaded
        if key in self._custom_map:
            path = Path(self._custom_map[key])
            if path.exists():
                return path

        # Phrase mapping
        if key in PHRASE_TO_STICKER:
            mapped = PHRASE_TO_STICKER[key]
            path = self.MEME_DIR / f"{mapped}.png"
            if path.exists():
                return path
            if mapped in self._custom_map:
                path = Path(self._custom_map[mapped])
                if path.exists():
                    return path

        return None

    def list_all(self) -> list[str]:
        builtin = sorted(STICKER_SPECS.keys())
        custom = sorted(self._custom_map.keys())
        return builtin + custom
