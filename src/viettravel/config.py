from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    # Pin an exact model id - never a floating alias like ":latest".
    openai_model: str = "gpt-4o-mini"

    # Agent loop budget: max tool-calling iterations per chat turn (02-D7).
    agent_max_iterations: int = 15

    # Model roles (06-D1): tier per step, resolved per call - never at call
    # sites. Empty values fall back: guardrail -> openai_model,
    # summary -> guardrail -> openai_model. The fallback stays unset until it
    # has eval parity (06-D12).
    guardrail_model: str = ""
    summary_model: str = ""
    openai_model_fallback: str = ""

    # Per-turn budget caps (02-D8), enforced in code before each LLM call.
    # The USD cap is derived from the token cap and the price rows below when
    # left at 0; set it explicitly to override.
    agent_turn_token_budget: int = 60_000
    agent_turn_wall_clock_s: int = 120
    agent_turn_usd_cap: float = 0.0
    usd_per_1m_input_tokens: float = 0.15
    usd_per_1m_output_tokens: float = 0.60

    # Daily cost caps (08-D15): warn at 80%, degrade new turns at 100%.
    agent_user_day_usd_cap: float = 2.0
    agent_daily_usd_cap: float = 5.0

    # Guardrails (04-D5): the LLM relevance/safety classifier can be switched
    # off under load; the deterministic blocklist always runs.
    guardrail_llm_classifier: bool = True

    # Approval audit retention, days (05-D11). Rows older than this are
    # cleaned up with the session TTL sweep.
    approval_log_days: int = 180

    # Chat session retention, days (03-D12); 0 disables the sweep.
    chat_session_ttl_days: int = 90

    # Within-turn transcript budget in estimated tokens (03-D6): tool results
    # older than the last exchange skeletonize above this.
    agent_context_compact_tokens: int = 12_000

    # Cross-turn history budget in estimated tokens (03-D2/D5); the oldest
    # turns drop first. (LLM summarization of the dropped span lands with the
    # summarizer role.)
    agent_history_token_budget: int = 15_000

    # SQLite database file (created automatically on first use).
    database_path: str = "data/viettravel.db"

    app_lang: str = "vi"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
