"""Runtime configuration. Phase 1 needs no secrets and runs offline."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "deterministic"  # deterministic | azure_openai
    azure_openai_endpoint: str | None = None
    azure_openai_deployment: str | None = None
    # The API key is read by the provider client from the environment in
    # Phase 2 and is never stored on this object or logged.

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "deterministic"),
            azure_openai_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
            azure_openai_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT"),
        )
