"""Configuration from the environment. No secrets are ever read from files in the repo."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, fields


@dataclass(frozen=True)
class Settings:
    database_url: str
    pool_min: int = 1
    pool_max: int = 10
    health_timeout_s: float = 3.0
    # Bounded ingest (docs/adr/009): request bodies above this are rejected with 413.
    max_body_bytes: int = 5_000_000
    # Saturation (docs/adr/010): at this many queued+running jobs, new traces get 429.
    max_pending_jobs: int = 10_000
    # Queue (docs/adr/011): lease length, retry cap, exponential backoff base.
    visibility_timeout_s: float = 300.0
    max_attempts: int = 5
    retry_backoff_s: float = 5.0
    poll_interval_s: float = 1.0
    # How often a worker looks for content to erase (ADR-025). 0 turns the sweep off in this worker.
    retention_sweep_s: float = 10.0
    # Jobs one worker process scores at the same time. Judge calls are mostly waiting, so threads are
    # enough; the default of 1 suits a local model that serves one request at a time (ADR-023).
    worker_concurrency: int = 1
    db_retry_max_s: float = 30.0  # worker backoff cap while the database is unreachable (ADR-011)
    # Worker Prometheus port (vault 4.17); 0 disables it. The API serves /metrics on its own port.
    worker_metrics_port: int = 9091
    # When set, GET /metrics requires "Authorization: Bearer <token>" (LEDGER_METRICS_TOKEN). Empty =
    # open, for in-cluster scraping behind a ClusterIP Service. Never shown in repr or logs.
    metrics_token: str = field(default="", repr=False)
    # Scores written before this many per (project, scorer) are low_confidence (ADR-015).
    cold_start_min_samples: int = 30
    # A score strictly below the case threshold proposes a candidate case (ADR-016);
    # per-scorer overrides as "scorer=value" entries (comma-separated in LEDGER_CASE_THRESHOLDS).
    case_threshold: float = 0.5
    case_thresholds: tuple[str, ...] = ()
    # Candidate dedup: "structural" folds matching candidates as duplicates (vault 3.3); "off" only records
    # signatures. Default off: L4 measured structural precision 49% (kill threshold fired), ADR-017.
    dedup: str = "off"
    # Built review queue (web/dist) served at /ui/ when present; the image puts it at /app/web/dist.
    ui_dir: str = "web/dist"
    # Scorers enqueued for every ingested turn (comma-separated in LEDGER_SCORERS).
    scorers: tuple[str, ...] = ("task_completion",)
    # L1b decomposition is opt-in until blind human-label validation (ADR-006a).
    task_completion_mode: str = "original"
    # Judge (OpenAI-compatible). Empty base_url/model = no judge: only programmatic scorers can run.
    # Temperature has no default on purpose (strings here; parsed by JudgeConfig.from_settings).
    judge_base_url: str = ""
    judge_model: str = ""
    judge_api_key_env: str = ""
    judge_temperature: str = ""
    judge_extra_body: str = ""
    judge_max_tokens: int = 1024
    judge_timeout_s: float = 120.0
    # The agent-under-test's model; a judge with the same model triggers a self-preference warning.
    agent_model: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        url = env.get("LEDGER_DATABASE_URL", "")
        if not url:
            raise RuntimeError("LEDGER_DATABASE_URL is not set")
        kwargs: dict[str, object] = {"database_url": url}
        for f in fields(cls):
            raw = env.get(f"LEDGER_{f.name.upper()}", "")
            if f.name == "database_url" or raw == "":
                continue
            if isinstance(f.default, tuple):
                kwargs[f.name] = tuple(s.strip() for s in raw.split(",") if s.strip())
            else:
                kwargs[f.name] = type(f.default)(raw)
        return cls(**kwargs)  # type: ignore[arg-type]
