"""User profile memory — remembers names, preferences, and important facts.

The AI builds a profile for each user over time. Key facts (name, city, job,
interests, etc.) are stored and injected into every conversation so the AI
never forgets who it's talking to.
"""

from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Optional

from utils.logger import log


class UserProfile:
    """Persistent memory for a single user."""

    def __init__(self, user_id: str):
        self.user_id = user_id
        self.facts: dict[str, str] = {}     # key → value, e.g. "name" → "小明"
        self.likes: list[str] = []
        self.dislikes: list[str] = []
        self.notes: list[str] = []           # Free-form important notes
        self.updated_at: float = 0.0

    def add_fact(self, key: str, value: str):
        self.facts[key] = value
        import time
        self.updated_at = time.time()

    def to_prompt_context(self) -> str:
        """Format profile as a compact context block for the system prompt."""
        parts = []

        if self.facts.get("name"):
            parts.append(f"用户的名字是{self.facts['name']}")
            if self.facts.get("gender"):
                parts.append(f"性别{self.facts['gender']}")

        if self.facts.get("city"):
            parts.append(f"用户在{self.facts['city']}")

        if self.facts.get("job"):
            parts.append(f"用户是{self.facts['job']}")

        other = {k: v for k, v in self.facts.items()
                 if k not in ("name", "gender", "city", "job")}
        if other:
            for k, v in other.items():
                parts.append(f"{k}: {v}")

        if self.likes:
            parts.append(f"喜欢: {', '.join(self.likes[:10])}")
        if self.dislikes:
            parts.append(f"不喜欢: {', '.join(self.dislikes[:10])}")
        if self.notes:
            parts.append(f"其他: {'; '.join(self.notes[:5])}")

        return "\n".join(parts) if parts else ""

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "facts": self.facts,
            "likes": self.likes,
            "dislikes": self.dislikes,
            "notes": self.notes,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "UserProfile":
        p = cls(data.get("user_id", ""))
        p.facts = data.get("facts", {})
        p.likes = data.get("likes", [])
        p.dislikes = data.get("dislikes", [])
        p.notes = data.get("notes", [])
        p.updated_at = data.get("updated_at", 0.0)
        return p


class MemoryManager:
    """Manages user profiles, persists to disk."""

    STORE_DIR = None  # Set from main

    def __init__(self):
        if self.STORE_DIR is None:
            self.STORE_DIR = Path(__file__).parent.parent / "data" / "profiles"
        self.STORE_DIR.mkdir(parents=True, exist_ok=True)

    def _profile_path(self, user_id: str) -> Path:
        safe = re.sub(r'[^a-zA-Z0-9_-]', '_', user_id[-32:])
        return self.STORE_DIR / f"{safe}.json"

    def get(self, user_id: str) -> UserProfile:
        path = self._profile_path(user_id)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return UserProfile.from_dict(data)
        return UserProfile(user_id)

    def save(self, profile: UserProfile):
        path = self._profile_path(profile.user_id)
        path.write_text(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2))

    def update_from_conversation(self, user_id: str, user_msg: str, ai_reply: str):
        """Extract and store important facts from a conversation turn."""
        profile = self.get(user_id)

        # Simple regex-based fact extraction
        # Name detection
        m = re.search(r'(?:我叫|我是|叫我|名字[是为])\s*[「"“]?(.{1,8})[」"”]?', user_msg)
        if m:
            name = m.group(1).strip()
            if len(name) <= 6 and name not in ("什么", "谁", "不知道", "没有"):
                profile.add_fact("name", name)
                log.info(f"记忆: {user_id[-12:]} 名字={name}")

        # City detection
        m = re.search(r'(?:我在|住在|搬到|来)\s*([一-鿿]{2,4}(?:市|县|区|省))', user_msg)
        if m:
            profile.add_fact("city", m.group(1))

        # Job detection
        m = re.search(r'(?:我是|做|干)[一]?(?:个|名)?([一-鿿]{2,6}(?:师|员|生|家|工|人|员))', user_msg)
        if m:
            profile.add_fact("job", m.group(1))

        # Like detection
        m = re.search(r'(?:我喜欢|我爱|我超爱|我好喜欢)\s*(.{2,20})', user_msg)
        if m:
            like = m.group(1).strip().rstrip("。！？.!?")
            if like not in profile.likes and len(like) <= 20:
                profile.likes.append(like)
                profile.likes = profile.likes[-20:]  # Keep last 20

        # Dislike detection
        m = re.search(r'(?:我讨厌|我不喜欢|我烦|我恨)\s*(.{2,20})', user_msg)
        if m:
            dislike = m.group(1).strip().rstrip("。！？.!?")
            if dislike not in profile.dislikes and len(dislike) <= 20:
                profile.dislikes.append(dislike)
                profile.dislikes = profile.dislikes[-20:]

        # Gender
        if "我是男的" in user_msg or "我是男生" in user_msg:
            profile.add_fact("gender", "男")
        elif "我是女的" in user_msg or "我是女生" in user_msg:
            profile.add_fact("gender", "女")

        self.save(profile)
