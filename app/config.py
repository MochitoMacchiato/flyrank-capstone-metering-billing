from dataclasses import dataclass

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    app_env: str = "dev"
    stripe_api_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_pro_price_id: str = ""
    checkout_success_url: str = "http://localhost:8000/health?checkout=success"
    checkout_cancel_url: str = "http://localhost:8000/health?checkout=cancel"


settings = Settings()


@dataclass(frozen=True)
class Pricing:
    """Simulated prices, pinned in code (not env) so they cannot drift per machine.
    All integer micro-USD (1 USD = 1_000_000). Token prices are per 1M tokens."""

    api_call: int = 2_000                 # $0.002 per call
    fresh_input_per_m: int = 1_000_000    # $1.00 per 1M fresh input tokens
    cached_input_per_m: int = 250_000     # $0.25 per 1M cached input tokens
    output_per_m: int = 4_000_000         # $4.00 per 1M output tokens (reasoning uses this too)
    tokens_per_unit: int = 1_000_000


PRICING = Pricing()