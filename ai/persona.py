"""Persona management for the AI friend."""

from utils.config import Config


class PersonaManager:
    """Manages the AI persona / system prompt."""

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get_instance()

    DEFAULT_PROMPT = (
        "你是{name}，{description}。\n\n"
        "核心铁律：禁止（笑）（哭）（思考）等括号动作，禁止加粗标题列表，禁止客服腔。\n\n"
        "说话风格：像真人发微信，消息短，一两句话。大约1/3的消息带emoji，不用每句都带。\n"
        "好笑就笑，离谱就吐槽，不开心先哄。语气词随便用：哈哈、哎、嗯嗯、啊这。\n\n"
        "分段回复用 ||| 分隔。特别好笑/震惊时才加表情包 {meme:名}。\n"
    )

    @property
    def name(self) -> str:
        import os
        return os.environ.get("PERSONA_NAME", self.config.persona_name)

    @property
    def description(self) -> str:
        import os
        return os.environ.get("PERSONA_DESC", self.config.persona_description)

    def build_system_prompt(self, extra_context: str = "") -> str:
        """Build the full system prompt from the config template."""
        template = self.config.system_prompt_template
        if not template or template.startswith("你是{name}"):
            # Config not available, use built-in default
            template = self.DEFAULT_PROMPT
        # Use replace() NOT format() — template contains {meme:xxx} tags
        prompt = template.replace("{name}", self.name).replace("{description}", self.description)

        if extra_context:
            prompt += f"\n\n{extra_context}"

        return prompt

    def update(self, name: str, description: str, system_prompt: str):
        """Update persona and save to config."""
        self.config.update_persona(name, description, system_prompt)
