import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# the project's .env, wherever forge is started from (an installed `forge` runs from any folder)
load_dotenv(ROOT / ".env")

# Each pipeline stage asks for a model by role, not by name. The judge is
# deliberately a different model family from the agent so it doesn't grade
# its own writing style (self-preference bias).
ROLES = ("interviewer", "generator", "agent", "judge", "critic")


@dataclass
class Provider:
    name: str
    base_url: str
    api_key_env: str | None
    models: dict[str, str]
    # requests / tokens per minute we allow ourselves per model; free tiers are strict
    rpm: int = 0
    tpm: int = 0
    # seconds per request; local models can take minutes to load on first use
    timeout: float = 120
    # extra request params keyed by model-name prefix
    extra: dict[str, dict] = field(default_factory=dict)

    def extra_for(self, model: str) -> dict:
        for prefix, params in self.extra.items():
            if model.startswith(prefix):
                return params
        return {}

    @property
    def api_key(self) -> str:
        if self.api_key_env is None:
            return "ollama"
        key = os.getenv(self.api_key_env, "")
        if not key:
            raise RuntimeError(f"{self.api_key_env} is not set (see .env.example)")
        return key


PROVIDERS = {
    "groq": Provider(
        name="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        # roles are spread over three models because free-tier limits are per model
        models={
            "interviewer": "openai/gpt-oss-20b",
            "generator": "openai/gpt-oss-120b",
            "agent": "openai/gpt-oss-20b",
            "judge": "qwen/qwen3.8-27b",
            "critic": "openai/gpt-oss-120b",
        },
        # free-tier safe defaults; on a paid tier raise them with FORGE_RPM / FORGE_TPM
        rpm=int(os.getenv("FORGE_RPM", "28")),
        tpm=int(os.getenv("FORGE_TPM", "7500")),
        extra={"openai/gpt-oss": {"reasoning_effort": "low"}},
    ),
    "ollama": Provider(
        name="ollama",
        base_url=os.getenv("OLLAMA_URL", "http://localhost:11434/v1"),
        api_key_env=None,
        models={
            "interviewer": "qwen2.5:3b",
            "generator": "qwen2.5:7b",
            "agent": "qwen2.5:3b",
            "judge": "llama3.2:3b",
            "critic": "qwen2.5:3b",
        },
        timeout=600,
    ),
}


@dataclass
class Settings:
    provider: Provider
    overrides: dict[str, str] = field(default_factory=dict)
    cache_dir: Path = ROOT / ".cache" / "llm"

    def model(self, role: str) -> str:
        if role not in ROLES:
            raise KeyError(f"unknown role {role!r}")
        return self.overrides.get(role) or self.provider.models[role]


def load_settings(provider: str | None = None) -> Settings:
    name = provider or os.getenv("FORGE_PROVIDER", "groq")
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}, expected one of {sorted(PROVIDERS)}")
    # FORGE_MODEL_JUDGE=... etc. lets you swap a single role without code changes
    overrides = {r: os.environ[f"FORGE_MODEL_{r.upper()}"] for r in ROLES if os.getenv(f"FORGE_MODEL_{r.upper()}")}
    return Settings(provider=PROVIDERS[name], overrides=overrides)
