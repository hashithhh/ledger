"""Configuration from the environment. No secrets are ever read from files in the repo."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_min: int = 1
    pool_max: int = 10
    health_timeout_s: float = 3.0
    # Bounded ingest (docs/adr/009): request bodies above this are rejected with 413.
    max_body_bytes: int = 5_000_000

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        url = env.get("LEDGER_DATABASE_URL", "")
        if not url:
            raise RuntimeError("LEDGER_DATABASE_URL is not set")
        kwargs: dict[str, object] = {"database_url": url}
        for f in fields(cls):
            key = f"LEDGER_{f.name.upper()}"
            if f.name != "database_url" and env.get(key, "") != "":
                kwargs[f.name] = type(f.default)(env[key])
        return cls(**kwargs)  # type: ignore[arg-type]
