"""GIF sticker library — locally generated animated stickers.

NO network needed — generates simple animated GIFs with Pillow.
Works everywhere, even behind the GFW.
"""

from __future__ import annotations
import asyncio
import json
import os
from pathlib import Path
from typing import Optional

from utils.logger import log


# ---------------------------------------------------------------------------
# GIF specs: (label, emoji, colors_for_animation)
# Each GIF cycles through 4 color backgrounds with the emoji bouncing
# ---------------------------------------------------------------------------

GIF_SPECS = {
    "haha":     ("哈哈", "😂", ["#FFD93D", "#FF6B6B", "#6C5CE7", "#00B894"]),
    "xswl":     ("笑死", "🤣", ["#FFD93D", "#E17055", "#FDCB6E", "#00B894"]),
    "cry":      ("哭了", "😭", ["#74B9FF", "#A29BFE", "#6C5CE7", "#0984E3"]),
    "sad":      ("难过", "😢", ["#74B9FF", "#B2BEC3", "#636E72", "#A29BFE"]),
    "shock":    ("震惊", "😱", ["#E17055", "#FF6B6B", "#D63031", "#FDCB6E"]),
    "angry":    ("生气", "😤", ["#D63031", "#E17055", "#FF6B6B", "#FF7675"]),
    "love":     ("爱你", "❤️", ["#E84393", "#FD79A8", "#FF7675", "#F8BBD0"]),
    "yeah":     ("耶", "🎉", ["#6C5CE7", "#00B894", "#FDCB6E", "#FFD93D"]),
    "zan":      ("点赞", "👍", ["#00B894", "#00CEC9", "#0984E3", "#6C5CE7"]),
    "clap":     ("鼓掌", "👏", ["#FDCB6E", "#FFD93D", "#E17055", "#6C5CE7"]),
    "sleep":    ("困了", "😴", ["#636E72", "#B2BEC3", "#2D3436", "#DFE6E9"]),
    "facepalm": ("无语", "🤦", ["#B2BEC3", "#636E72", "#DFE6E9", "#74B9FF"]),
    "think":    ("思考", "🤔", ["#A29BFE", "#6C5CE7", "#74B9FF", "#B2BEC3"]),
    "hug":      ("抱抱", "🫂", ["#E84393", "#FD79A8", "#FDCB6E", "#FFD93D"]),
    "doge":     ("狗头", "🐶", ["#FDCB6E", "#E17055", "#FFD93D", "#00B894"]),
    "cat":      ("猫猫", "🐱", ["#FDCB6E", "#FFD93D", "#E17055", "#A29BFE"]),
    "bye":      ("拜拜", "👋", ["#74B9FF", "#A29BFE", "#6C5CE7", "#B2BEC3"]),
    "fight":    ("加油", "💪", ["#E17055", "#FF6B6B", "#D63031", "#FDCB6E"]),
    "popcorn":  ("吃瓜", "🍿", ["#FDCB6E", "#FFD93D", "#E17055", "#00B894"]),
    "dance":    ("跳舞", "💃", ["#E84393", "#6C5CE7", "#00B894", "#FFD93D"]),
    "thanks":   ("谢谢", "🙏", ["#00B894", "#00CEC9", "#74B9FF", "#A29BFE"]),
}

GIF_ALIASES = {
    "hh": "haha", "hhh": "haha", "笑": "haha", "好笑": "haha",
    "哭": "cry", "泪": "cry", "呜呜": "cry",
    "惊": "shock", "wc": "shock", "卧槽": "shock",
    "怒": "angry", "气": "angry",
    "❤": "love", "爱心": "love", "亲": "love",
    "庆祝": "yeah", "开心": "yeah", "高兴": "yeah",
    "好": "zan", "棒": "zan", "nb": "zan", "牛": "zan",
    "睡": "sleep", "晚安": "sleep", "困": "sleep",
    "抱": "hug", "抱抱": "hug",
    "猫": "cat", "猫咪": "cat",
    "狗": "doge", "狗头": "doge",
    "88": "bye", "再见": "bye", "拜": "bye",
    "加油": "fight", "冲": "fight",
    "八卦": "popcorn", "吃瓜": "popcorn", "看戏": "popcorn",
    "跳": "dance",
    "谢": "thanks", "感谢": "thanks", "多谢": "thanks",
    "鼓掌": "clap", "掌声": "clap",
    "？？": "facepalm", "无语": "facepalm", "…": "facepalm",
    "想": "think", "思考": "think",
}


class GifManager:
    """Generates and caches animated GIF stickers locally. No network."""

    GIF_DIR = Path(__file__).parent.parent / "data" / "gifs"

    def __init__(self):
        self.GIF_DIR.mkdir(parents=True, exist_ok=True)
        self._ensure_gifs()

    def _ensure_gifs(self):
        """Generate all GIFs on first run."""
        for key, (label, emoji, colors) in GIF_SPECS.items():
            path = self.GIF_DIR / f"{key}.gif"
            if not path.exists():
                try:
                    self._generate_gif(path, emoji, label, colors)
                    log.debug(f"Generated GIF: {key}.gif")
                except Exception as e:
                    log.warning(f"Failed to generate GIF {key}: {e}")

    def _generate_gif(self, path: Path, emoji: str, label: str, colors: list[str]):
        """Generate a simple animated GIF with bouncing emoji."""
        from PIL import Image, ImageDraw, ImageFont

        size = 320
        frames = []
        num_frames = 12

        # Try to load emoji font
        font = None
        for fp in [
            "C:/Windows/Fonts/seguiemj.ttf",
            "C:/Windows/Fonts/segui.ttf",
            "C:/Windows/Fonts/msyh.ttf",
            "/System/Library/Fonts/Apple Color Emoji.ttc",
        ]:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, 100)
                    break
                except Exception:
                    continue

        # Try label font
        label_font = None
        for fp in ["C:/Windows/Fonts/msyh.ttf", "C:/Windows/Fonts/arial.ttf"]:
            if os.path.exists(fp):
                try:
                    label_font = ImageFont.truetype(fp, 36)
                    break
                except Exception:
                    continue

        cx, cy = size // 2, size // 2

        for i in range(num_frames):
            color_idx = i % len(colors)
            r, g, b = int(colors[color_idx][1:3], 16), int(colors[color_idx][3:5], 16), int(colors[color_idx][5:7], 16)

            frame = Image.new("RGBA", (size, size), (255, 255, 255, 0))
            draw = ImageDraw.Draw(frame)

            # Pulsing circle background
            pulse = 1.0 + 0.08 * (i % 4)  # 4-frame pulse cycle
            r_circle = int((size // 2 - 15) * pulse)
            draw.ellipse([cx - r_circle, cy - r_circle, cx + r_circle, cy + r_circle],
                         fill=(r, g, b, 255))

            # Bouncing emoji
            bounce = abs((i - num_frames // 2) / (num_frames // 2))  # 0→1→0
            y_offset = int(-30 * bounce)
            if font:
                bbox = draw.textbbox((0, 0), emoji, font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                draw.text((cx - tw // 2, cy - th // 2 + y_offset - 10), emoji, font=font, embedded_color=True)
            else:
                draw.text((cx - 50, cy - 50 + y_offset), emoji, font=None)

            # Rotating label at bottom
            label_alpha = 255 - int(50 * abs(i % 4 - 2) / 2)
            draw.text((cx - 30, cy + 55), label, fill=(255, 255, 255, label_alpha), font=label_font)

            frames.append(frame)

        # Save as animated GIF
        frames[0].save(
            path, save_all=True, append_images=frames[1:],
            duration=120, loop=0, disposal=2,
        )
        log.debug(f"  Created: {path} ({len(frames)} frames)")

    def get_gif_path(self, keyword: str) -> Optional[Path]:
        """Get local file path for a GIF keyword."""
        key = keyword.strip().lower()

        if key in GIF_ALIASES:
            key = GIF_ALIASES[key]

        if key not in GIF_SPECS:
            return None

        path = self.GIF_DIR / f"{key}.gif"
        if path.exists():
            return path

        # Generate on demand
        label, emoji, colors = GIF_SPECS[key]
        try:
            self._generate_gif(path, emoji, label, colors)
            return path
        except Exception as e:
            log.warning(f"GIF generate failed: {e}")
            return None

    def get_available(self) -> list[str]:
        return sorted(self.GIF_DIR.glob("*.gif"))

    @property
    def count(self) -> int:
        return len(list(self.GIF_DIR.glob("*.gif")))
