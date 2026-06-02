"""Chat engine — supports Claude, DeepSeek, OpenAI, and any OpenAI-compatible API."""

from __future__ import annotations
import re
from typing import Optional, AsyncGenerator

from openai import AsyncOpenAI
from anthropic import AsyncAnthropic

from utils.config import Config
from utils.logger import log


# ---------------------------------------------------------------------------
# Reply cleanup — strip AI roleplay artifacts that ruin natural chat
# ---------------------------------------------------------------------------

# Patterns that look like action descriptions: （笑）（思考）（点头）etc.
_ACTION_PATTERNS = [
    # Chinese parentheses with short content (actions/emotions)
    (re.compile(r'[（(]\s*[^\）)]{1,10}\s*[\）)]'), ''),
    # Lines that are purely an action description
    (re.compile(r'^\s*[（(][^)）]*[)）]\s*$', re.MULTILINE), ''),
    # Asterisk actions: *laughs* *smiles*
    (re.compile(r'\*[^*]{1,15}\*'), ''),
    # Tilde actions: ~laughs~
    (re.compile(r'\~[^~]{1,15}\~'), ''),
    # Square bracket actions: [微笑] [大笑]
    (re.compile(r'\[[^\]]{1,10}\]'), ''),
    # Double/multiple consecutive newlines → single
    (re.compile(r'\n{3,}'), '\n\n'),
    # Leading action at very start of message
    (re.compile(r'^[（(][^)）]*[)）]\s*'), ''),
]


def clean_reply(text: str) -> str:
    """Remove AI roleplay artifacts from a reply, making it read like natural human chat."""
    if not text:
        return text

    for pattern, replacement in _ACTION_PATTERNS:
        text = pattern.sub(replacement, text)

    # Remove leading/trailing whitespace
    text = text.strip()

    # If the entire reply became empty after cleanup, return a fallback
    if not text:
        return "嗯嗯"

    return text


# ---------------------------------------------------------------------------
# Chat Engine
# ---------------------------------------------------------------------------


class ChatEngine:
    """Multi-provider AI chat engine.

    Supports:
      - Anthropic (Claude)  → set provider: "anthropic"
      - DeepSeek             → set provider: "openai", base_url: "https://api.deepseek.com/v1"
      - OpenAI / compatible  → set provider: "openai", base_url: "..." (any OpenAI-compatible API)
    """

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get_instance()
        self._anthropic: Optional[AsyncAnthropic] = None
        self._openai: Optional[AsyncOpenAI] = None

    @property
    def provider(self) -> str:
        """'anthropic' or 'openai'"""
        return self.config.get("ai.provider", "anthropic")

    @property
    def base_url(self) -> str:
        """Base URL for OpenAI-compatible APIs."""
        return self.config.get("ai.base_url", "https://api.deepseek.com/v1")

    # ---- Clients ----

    @property
    def anthropic(self) -> AsyncAnthropic:
        if self._anthropic is None:
            key = self.config.api_key
            if not key or "YOUR_" in key:
                raise ValueError("请先设置 api_key（config.yaml 或环境变量 AI_API_KEY）")
            self._anthropic = AsyncAnthropic(api_key=key)
        return self._anthropic

    @property
    def openai(self) -> AsyncOpenAI:
        if self._openai is None:
            key = self.config.api_key
            if not key or "YOUR_" in key:
                raise ValueError("请先设置 api_key（config.yaml 或环境变量 AI_API_KEY）")
            self._openai = AsyncOpenAI(api_key=key, base_url=self.base_url)
        return self._openai

    # ---- Main generate method ----

    async def generate(
        self,
        system_prompt: str,
        user_message: str,
        history: list[dict] | None = None,
        rag_context: str = "",
    ) -> str:
        """Generate a reply. Routes to the correct provider automatically."""
        if self.provider == "anthropic":
            reply = await self._generate_anthropic(system_prompt, user_message, history, rag_context)
        else:
            reply = await self._generate_openai(system_prompt, user_message, history, rag_context)

        return clean_reply(reply)

    # ---- Anthropic (Claude) ----

    async def _generate_anthropic(
        self,
        system_prompt: str,
        user_message: str,
        history: list[dict] | None,
        rag_context: str,
    ) -> str:
        messages = []
        if history:
            for h in history:
                messages.append({"role": h["role"], "content": h["content"]})

        user_content = self._build_user_content(user_message, rag_context)
        messages.append({"role": "user", "content": user_content})

        try:
            resp = await self.anthropic.messages.create(
                model=self.config.ai_model,
                max_tokens=self.config.max_tokens,
                temperature=self.config.temperature,
                system=system_prompt,
                messages=messages,
            )
            text = ""
            for block in resp.content:
                if block.type == "text":
                    text += block.text
            return text.strip()

        except Exception as e:
            log.error(f"Claude API 错误: {e}")
            return "抱歉，我现在有点困了，待会儿再聊 😴"

    # ---- OpenAI-compatible (DeepSeek / OpenAI / custom) ----

    async def _generate_openai(
        self,
        system_prompt: str,
        user_message: str,
        history: list[dict] | None,
        rag_context: str,
    ) -> str:
        messages = [{"role": "system", "content": system_prompt}]

        if history:
            for h in history:
                messages.append({"role": h["role"], "content": h["content"]})

        user_content = self._build_user_content(user_message, rag_context)
        messages.append({"role": "user", "content": user_content})

        try:
            resp = await self.openai.chat.completions.create(
                model=self.config.ai_model,
                max_tokens=self.config.max_tokens,
                temperature=self.config.temperature,
                frequency_penalty=0.5,   # Prevent word/phrase repetition
                presence_penalty=0.3,    # Encourage topical diversity
                messages=messages,
            )
            return resp.choices[0].message.content.strip() or ""

        except Exception as e:
            log.error(f"API 错误: {e}")
            return "抱歉，我现在有点困了，待会儿再聊 😴"

    # ---- Shared helpers ----

    def _build_user_content(self, user_message: str, rag_context: str) -> str:
        if not rag_context:
            return user_message

        # Frame RAG context as "memories", not "search results"
        return (
            f"[以下是你和用户之前的聊天片段，像回忆一样参考这些来聊天，"
            f"自然地融入对话，不要逐条引用：]\n\n"
            f"{rag_context}\n\n"
            f"[现在，用上面那些回忆的语气和风格，自然地回复下面这条消息]\n"
            f"用户：{user_message}"
        )
