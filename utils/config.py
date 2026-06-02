"""Configuration loader - reads config.yaml and provides typed access."""

import os
import yaml
from pathlib import Path
from typing import Any, Optional


class Config:
    """Singleton config loaded from config.yaml, with env var overrides."""

    _instance: Optional["Config"] = None

    def __init__(self, config_path: str | None = None):
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config.yaml"
        self._path = Path(config_path)
        self._data: dict[str, Any] = {}
        self.reload()

    @classmethod
    def get_instance(cls, config_path: str | None = None) -> "Config":
        if cls._instance is None:
            cls._instance = cls(config_path)
        return cls._instance

    def reload(self):
        if self._path.exists():
            with open(self._path, "r", encoding="utf-8") as f:
                self._data = yaml.safe_load(f) or {}
        self._apply_env_overrides()

    def _apply_env_overrides(self):
        """Override config values from environment variables."""
        env_map = {
            "AI_API_KEY": "ai.api_key",
            "AI_MODEL": "ai.model",
            "WEB_PORT": "web.port",
        }
        for env_var, dotted_key in env_map.items():
            val = os.environ.get(env_var)
            if val:
                self._set_dotted(dotted_key, val)

    def _set_dotted(self, key: str, value: str):
        parts = key.split(".")
        d = self._data
        for part in parts[:-1]:
            if part not in d:
                d[part] = {}
            d = d[part]
        # Cast to appropriate type
        existing = d.get(parts[-1])
        if isinstance(existing, int):
            value = int(value)  # type: ignore[assignment]
        elif isinstance(existing, float):
            value = float(value)  # type: ignore[assignment]
        d[parts[-1]] = value

    def get(self, dotted_key: str, default: Any = None) -> Any:
        """Get a nested config value by dotted key, e.g. 'ai.model'."""
        parts = dotted_key.split(".")
        d = self._data
        for part in parts:
            if not isinstance(d, dict) or part not in d:
                return default
            d = d[part]
        return d

    @property
    def ilink_base_url(self) -> str:
        return self.get("ilink.base_url", "https://ilinkai.weixin.qq.com")

    @property
    def api_key(self) -> str:
        return self.get("ai.api_key", "")

    @property
    def ai_model(self) -> str:
        return self.get("ai.model", "claude-sonnet-4-6")

    @property
    def max_tokens(self) -> int:
        return self.get("ai.max_tokens", 1024)

    @property
    def temperature(self) -> float:
        return self.get("ai.temperature", 0.7)

    @property
    def persona_name(self) -> str:
        return self.get("persona.name", "小AI")

    @property
    def persona_description(self) -> str:
        return self.get("persona.description", "")

    @property
    def system_prompt_template(self) -> str:
        return self.get("persona.system_prompt", "")

    @property
    def embedding_model(self) -> str:
        return self.get("rag.embedding_model", "paraphrase-multilingual-MiniLM-L12-v2")

    @property
    def rag_top_k(self) -> int:
        return self.get("rag.top_k", 5)

    @property
    def rag_chunk_size(self) -> int:
        return self.get("rag.chunk_size", 500)

    @property
    def rag_chunk_overlap(self) -> int:
        return self.get("rag.chunk_overlap", 100)

    @property
    def use_api_embeddings(self) -> bool:
        return self.get("rag.use_api_embeddings", False)

    @property
    def recent_messages(self) -> int:
        return self.get("memory.recent_messages", 20)

    @property
    def web_host(self) -> str:
        return self.get("web.host", "127.0.0.1")

    @property
    def web_port(self) -> int:
        return self.get("web.port", 8080)

    @property
    def web_password(self) -> str:
        return self.get("web.password", "")

    def save(self):
        """Save current config back to file."""
        with open(self._path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self._data, f, allow_unicode=True, default_flow_style=False)

    def update_persona(self, name: str, description: str, system_prompt: str):
        """Update persona settings."""
        self._data.setdefault("persona", {})
        self._data["persona"]["name"] = name
        self._data["persona"]["description"] = description
        self._data["persona"]["system_prompt"] = system_prompt
        self.save()
