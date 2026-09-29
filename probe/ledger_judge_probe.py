#!/usr/bin/env python3
"""Ledger P0 judge probe: can an LLM judge score the same turn consistently?

Subcommands (see README.md):
  check   ping each configured judge once; print only what was observed
  freeze  validate inputs and write FROZEN.json (hashes of every input)
  run     score every turn; refuses unless FROZEN.json matches; resumable
  report  compute metrics from results/calls.jsonl -> results/report.{md,json}

Only the two LLM-judged scorers (task completion, groundedness) are probed.
Tool-call correctness and path efficiency are programmatic: their run-to-run
sigma is 0 by construction.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import warnings
from collections import Counter
from pathlib import Path

import httpx
import numpy as np
import yaml
from scipy import stats

SCORERS = ("task_completion", "groundedness")
# Each scorer is compared against its own blind label field in labels.jsonl.
LABEL_FIELD = {"task_completion": "task_completed", "groundedness": "grounded"}
LABELING_PLACEHOLDER = "TO BE WRITTEN BY THE OWNER"
CONSTRAINED_MODES = ("none", "json_object", "json_schema")
# `check` spill heuristic: GPU memory gained on load below this fraction of the
# model's size suggests layers were offloaded to system RAM.
SPILL_RATIO = 0.8
PARAPHRASES = ("para1", "para2", "para3")
VARIANTS = ("canonical",) + PARAPHRASES
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")
KNOWN_PLACEHOLDERS = {"QUESTION", "RETRIEVED_CONTEXT", "ANSWER", "TOOL_CALLS"}
RATE_LIMIT_HEADER_RE = re.compile(r"ratelimit|rate-limit|retry-after", re.IGNORECASE)
JUDGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
HTTP_RETRIES = 3
MAX_BACKOFF_S = 120.0
COMPLETED = ("ok", "parse_failure")
ALL_JUDGES_FIRE_TEXT = (
    "switch scorers to decomposed yes/no claim checks and re-probe before Phase 1."
)
CHECK_PROMPT = 'Reply with exactly this JSON and nothing else: {"ok": true}'
# Sent by `check` only when constrained decoding is declared: a JSON reply to a
# non-JSON instruction is observed evidence that the server enforces the constraint.
CONSTRAINT_PROBE_PROMPT = "Reply with the single word hello and nothing else."

EXIT_OK, EXIT_REFUSED, EXIT_INTERRUPTED = 0, 2, 3

# Indirection so tests can skip real backoff sleeps.
_sleep = time.sleep


class ProbeError(Exception):
    """A refusal or validation failure. Printed as-is; exit code 2."""


class RunInterrupted(Exception):
    """A judge call failed after retries. Completed calls are kept; rerun resumes."""


def warn(msg: str) -> None:
    print(f"WARNING: {msg}", file=sys.stderr)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- paths / io


class Paths:
    def __init__(self, root: Path):
        self.root = root
        self.config = root / "config.yaml"
        self.thresholds = root / "thresholds.yaml"
        self.prompts = root / "prompts"
        self.turns = root / "data" / "turns.jsonl"
        self.labels = root / "data" / "labels.jsonl"
        self.results = root / "results"
        self.calls = self.results / "calls.jsonl"
        self.check_log = self.results / "check.jsonl"
        self.report_md = self.results / "report.md"
        self.report_json = self.results / "report.json"
        self.frozen = root / "FROZEN.json"
        self.labeling = root / "LABELING.md"

    def prompt(self, scorer: str, variant: str) -> Path:
        return self.prompts / f"{scorer}.{variant}.txt"

    def frozen_inputs(self) -> list[Path]:
        files = [self.config, self.thresholds, self.turns, self.labels, self.labeling]
        files += [self.prompt(s, v) for s in SCORERS for v in VARIANTS]
        return files

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()


def file_sha256(path: Path) -> str:
    # CRLF -> LF before hashing, so a git checkout under eol=lf cannot change a
    # frozen hash on Windows. Every hashed file is text.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def script_sha256() -> str:
    return file_sha256(Path(__file__).resolve())


def load_yaml(path: Path) -> dict:
    if not path.exists():
        raise ProbeError(f"missing file: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ProbeError(f"{path.name}: expected a mapping at top level")
    return data


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        raise ProbeError(f"missing file: {path}")
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise ProbeError(f"{path.name} line {n}: invalid JSON ({e.msg})") from e
        if not isinstance(row, dict):
            raise ProbeError(f"{path.name} line {n}: expected a JSON object")
        rows.append(row)
    return rows


# ---------------------------------------------------------------- validation


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate_config(cfg: dict, *, for_check: bool = False) -> list[str]:
    """Raise ProbeError on invalid config; return warnings (self-preference).

    for_check=True relaxes what `check` does not use (temperature, agent_model),
    so judges can be pinged before those are decided.
    """
    errs = []
    temp = cfg.get("shipping_temperature")
    if temp is None:
        if not for_check:
            errs.append(
                "shipping_temperature is unset. Set it in config.yaml; "
                "the probe will not pick one for you."
            )
    elif not _is_number(temp) or temp < 0:
        errs.append(f"shipping_temperature must be a number >= 0, got {temp!r}")

    agent_model = cfg.get("agent_model")
    if agent_model is None and for_check:
        pass
    elif not isinstance(agent_model, str) or not agent_model.strip():
        errs.append("agent_model must be set (the model that produced the turns)")

    # Who wrote labels.jsonl. Anything other than "owner" puts a disclosure on the
    # report: agreement against non-owner labels is not evidence of human agreement.
    labeller = cfg.get("labeller")
    if not isinstance(labeller, str) or not labeller.strip():
        errs.append('labeller must be set: "owner", or who else wrote the labels')

    runs = cfg.get("runs") or {}
    for k in ("condition_a", "condition_b_per_paraphrase"):
        v = runs.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v < 2:
            errs.append(f"runs.{k} must be an integer >= 2, got {v!r}")
    for k in ("max_tokens", "timeout_s"):
        v = cfg.get(k)
        if not _is_number(v) or v <= 0:
            errs.append(f"{k} must be a positive number, got {v!r}")

    judges = cfg.get("judges")
    if not isinstance(judges, list) or not judges:
        errs.append("judges must be a non-empty list")
        judges = []
    seen = set()
    for i, j in enumerate(judges):
        where = f"judges[{i}]"
        if not isinstance(j, dict):
            errs.append(f"{where} must be a mapping")
            continue
        name = j.get("name")
        if not isinstance(name, str) or not JUDGE_NAME_RE.match(name):
            errs.append(f"{where}.name must match {JUDGE_NAME_RE.pattern}")
        elif name in seen:
            errs.append(f"duplicate judge name {name!r}")
        seen.add(name)
        for k in ("base_url", "model"):
            if not isinstance(j.get(k), str) or not j[k].strip():
                errs.append(f"{where}.{k} must be set")
        env = j.get("api_key_env")
        if env is not None and (not isinstance(env, str) or not env.strip()):
            errs.append(f"{where}.api_key_env must be a string or null")
        extra = j.get("extra_body", {}) or {}
        mode = j.get("constrained_decoding")
        if mode not in CONSTRAINED_MODES:
            errs.append(f"{where}.constrained_decoding must be one of {list(CONSTRAINED_MODES)}, got {mode!r}")
        if not isinstance(extra, dict):
            errs.append(f"{where}.extra_body must be a mapping")
        else:
            clash = {"model", "messages", "temperature", "max_tokens"} & set(extra)
            if clash:
                errs.append(f"{where}.extra_body may not override {sorted(clash)}")
            # The declared mode is what gets recorded, so it must agree with the body.
            # Only the OpenAI-style `response_format` key is recognised here; other
            # server-specific constraint keys are passed through unchecked.
            rf = extra.get("response_format")
            rf_type = rf.get("type") if isinstance(rf, dict) else None
            if mode == "none" and rf is not None:
                errs.append(f"{where}: extra_body.response_format is set but constrained_decoding is 'none'")
            elif mode in ("json_object", "json_schema"):
                if not extra:
                    errs.append(f"{where}: constrained_decoding is {mode!r} but extra_body is empty; "
                                "put the server's constraint parameter in extra_body")
                elif rf is not None and rf_type != mode:
                    errs.append(f"{where}: extra_body.response_format.type is {rf_type!r} "
                                f"but constrained_decoding is {mode!r}")
        size = j.get("model_size_mib")
        if size is not None and (not _is_number(size) or size <= 0):
            errs.append(f"{where}.model_size_mib must be a positive number or null")
        cw = j.get("context_window")
        if cw is not None and (not isinstance(cw, int) or isinstance(cw, bool) or cw <= 0):
            errs.append(f"{where}.context_window must be a positive integer or null")
        srcs = j.get("sources")
        if srcs is not None and (not isinstance(srcs, list) or not srcs
                                 or not all(isinstance(s, str) and s.strip() for s in srcs)):
            errs.append(f"{where}.sources must be null (all turns) or a non-empty list of source names")
        for k in ("price_per_1m_input_usd", "price_per_1m_output_usd"):
            v = j.get(k)
            if v is not None and (not _is_number(v) or v < 0):
                errs.append(f"{where}.{k} must be a number >= 0 or null")
        v = j.get("min_interval_s", 0)
        if not _is_number(v) or v < 0:
            errs.append(f"{where}.min_interval_s must be a number >= 0")
        if not isinstance(j.get("vram_probe", False), bool):
            errs.append(f"{where}.vram_probe must be true/false")
    if errs:
        raise ProbeError("config.yaml invalid:\n  - " + "\n  - ".join(errs))

    out = []
    for j in judges:
        if agent_model and j["model"].strip().lower() == agent_model.strip().lower():
            out.append(
                f"SELF-PREFERENCE RISK: judge {j['name']!r} uses model {j['model']!r}, "
                f"which equals agent_model. Judges tend to favour their own outputs."
            )
    return out


def validate_thresholds(th: dict) -> dict:
    try:
        l1 = th["L1"]
        agr = th["agreement"]
        target, kill = l1["target_sigma"], l1["kill_sigma"]
        checks = {
            "L1.target_sigma": _is_number(target),
            "L1.kill_sigma": _is_number(kill),
            "L1.sigma_ddof": l1["sigma_ddof"] in (0, 1),
            "L1.max_parse_failure_rate": _is_number(l1["max_parse_failure_rate"]),
            "pass_threshold": _is_number(th["pass_threshold"]),
            "agreement.bootstrap_resamples": isinstance(agr["bootstrap_resamples"], int),
            "agreement.bootstrap_seed": isinstance(agr["bootstrap_seed"], int),
            "agreement.ci": _is_number(agr["ci"]) and 0 < agr["ci"] < 1,
        }
    except (KeyError, TypeError) as e:
        raise ProbeError(f"thresholds.yaml missing key: {e}") from e
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise ProbeError(f"thresholds.yaml invalid values: {bad}")
    if not target < kill:
        raise ProbeError("thresholds.yaml: target_sigma must be < kill_sigma")
    return th


def validate_turns(rows: list[dict]) -> list[dict]:
    errs, ids = [], set()
    for n, t in enumerate(rows, 1):
        tid = t.get("id")
        if not isinstance(tid, str) or not tid:
            errs.append(f"turn #{n}: id must be a non-empty string")
            continue
        if tid in ids:
            errs.append(f"duplicate turn id {tid!r}")
        ids.add(tid)
        for k in ("question", "answer", "source"):
            if not isinstance(t.get(k), str) or not t[k].strip():
                errs.append(f"turn {tid}: {k} must be a non-empty string")
        ctx = t.get("retrieved_context")
        if not (isinstance(ctx, str) or (isinstance(ctx, list) and all(isinstance(c, str) for c in ctx))):
            errs.append(f"turn {tid}: retrieved_context must be a string or list of strings")
        if not isinstance(t.get("tool_calls"), list):
            errs.append(f"turn {tid}: tool_calls must be a list (use [] for none)")
    if not rows:
        errs.append("turns.jsonl is empty")
    if errs:
        raise ProbeError("turns.jsonl invalid:\n  - " + "\n  - ".join(errs))
    return rows


def validate_labels(rows: list[dict], turn_ids: list[str]) -> dict[str, dict]:
    errs, labels = [], {}
    allowed_keys = {"id", *LABEL_FIELD.values()}
    for n, row in enumerate(rows, 1):
        lid = row.get("id")
        if not isinstance(lid, str):
            errs.append(f"label #{n}: id must be a string")
            continue
        if lid in labels:
            errs.append(f"duplicate label for {lid!r}")
        extra = set(row) - allowed_keys
        if extra:
            errs.append(f"label {lid}: unexpected keys {sorted(extra)}")
        for field in LABEL_FIELD.values():
            if field not in row:
                errs.append(f"label {lid}: missing {field}")
            elif not isinstance(row[field], bool):
                errs.append(f"label {lid}: {field} must be true or false, got {row[field]!r}")
        labels[lid] = row
    missing = [t for t in turn_ids if t not in labels]
    extras = [lid for lid in labels if lid not in set(turn_ids)]
    if missing:
        errs.append(f"turns without a label: {missing}")
    if extras:
        errs.append(f"labels for ids not in turns.jsonl: {extras}")
    if errs:
        raise ProbeError("labels.jsonl invalid:\n  - " + "\n  - ".join(errs))
    return labels


def load_prompts(paths: Paths) -> dict[tuple[str, str], str]:
    errs, out = [], {}
    for s in SCORERS:
        canonical_ph = None
        for v in VARIANTS:
            p = paths.prompt(s, v)
            if not p.exists():
                errs.append(f"missing prompt {paths.rel(p)}")
                continue
            text = p.read_text(encoding="utf-8")
            ph = set(PLACEHOLDER_RE.findall(text))
            unknown = ph - KNOWN_PLACEHOLDERS
            if unknown:
                errs.append(f"{paths.rel(p)}: unknown placeholders {sorted(unknown)}")
            if not ph:
                errs.append(f"{paths.rel(p)}: no placeholders; the judge would see no turn")
            if v == "canonical":
                canonical_ph = ph
            elif canonical_ph is not None and ph != canonical_ph:
                errs.append(
                    f"{paths.rel(p)}: placeholders {sorted(ph)} differ from canonical "
                    f"{sorted(canonical_ph)}; paraphrases must see the same inputs"
                )
            out[(s, v)] = text
    if errs:
        raise ProbeError("prompts invalid:\n  - " + "\n  - ".join(errs))
    return out


def render(template: str, turn: dict) -> str:
    ctx = turn["retrieved_context"]
    if isinstance(ctx, list):
        ctx = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(ctx, 1)) or "(no context retrieved)"
    calls = json.dumps(turn["tool_calls"], indent=2, ensure_ascii=False) if turn["tool_calls"] else "(no tool calls)"
    values = {
        "QUESTION": turn["question"],
        "RETRIEVED_CONTEXT": ctx,
        "ANSWER": turn["answer"],
        "TOOL_CALLS": calls,
    }
    return PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


def validate_labeling(path: Path) -> None:
    """LABELING.md holds the owner's field definitions; it is frozen with the labels."""
    if not path.exists():
        raise ProbeError(f"missing file: {path} (the owner's label definitions)")
    text = path.read_text(encoding="utf-8")
    if LABELING_PLACEHOLDER in text:
        raise ProbeError(f"{path.name} still contains '{LABELING_PLACEHOLDER}'. "
                         "Write the field definitions before labelling and freezing.")
    missing = [f for f in LABEL_FIELD.values() if f not in text]
    if missing:
        raise ProbeError(f"{path.name} does not mention {missing}")


def load_all(paths: Paths) -> dict:
    """Load and validate every frozen input. Used by freeze, run, report."""
    cfg = load_yaml(paths.config)
    cfg_warnings = validate_config(cfg)
    th = validate_thresholds(load_yaml(paths.thresholds))
    turns = validate_turns(read_jsonl(paths.turns))
    empty = [f"{j['name']} (sources {j.get('sources')})" for j in cfg["judges"] if not judge_turns(turns, j)]
    if empty:
        raise ProbeError(f"no turns match these judges' sources: {empty}")
    validate_labeling(paths.labeling)
    labels = validate_labels(read_jsonl(paths.labels), [t["id"] for t in turns])
    prompts = load_prompts(paths)
    return {"cfg": cfg, "warnings": cfg_warnings, "th": th, "turns": turns,
            "labels": labels, "prompts": prompts}


# ---------------------------------------------------------------- judge output


def parse_judgement(content) -> tuple[dict | None, str | None]:
    """Strict parse. No fence stripping, no coercion. Returns (value, error)."""
    if not isinstance(content, str) or not content.strip():
        return None, "empty or non-string content"
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e.msg}"
    if not isinstance(obj, dict):
        return None, f"expected a JSON object, got {type(obj).__name__}"
    expected = {"score", "rationale", "low_confidence"}
    if set(obj) != expected:
        return None, f"keys {sorted(obj)} != {sorted(expected)}"
    score = obj["score"]
    if not _is_number(score) or not 0 <= score <= 1:
        return None, f"score must be a number in [0, 1], got {score!r}"
    if not isinstance(obj["rationale"], str) or not obj["rationale"].strip():
        return None, "rationale must be a non-empty string"
    if not isinstance(obj["low_confidence"], bool):
        return None, f"low_confidence must be a boolean, got {obj['low_confidence']!r}"
    return {"score": float(score), "rationale": obj["rationale"],
            "low_confidence": obj["low_confidence"]}, None


# ---------------------------------------------------------------- http client


class JudgeClient:
    """One OpenAI-compatible chat-completions client, driven by config."""

    def __init__(self, judge: dict, timeout_s: float, transport=None):
        self.judge = judge
        self.url = judge["base_url"].rstrip("/") + "/chat/completions"
        headers = {}
        env = judge.get("api_key_env")
        if env:
            key = os.environ.get(env)
            if not key:
                raise ProbeError(f"judge {judge['name']!r}: env var {env} is not set")
            headers["Authorization"] = f"Bearer {key}"
        self.http = httpx.Client(headers=headers, timeout=timeout_s, transport=transport)
        self.min_interval_s = float(judge.get("min_interval_s", 0) or 0)
        self._last_call = 0.0

    def close(self) -> None:
        self.http.close()

    def post(self, messages: list[dict], temperature=None, max_tokens=None) -> dict:
        """One HTTP exchange. Returns observed facts; raises httpx.TransportError."""
        wait = self.min_interval_s - (time.monotonic() - self._last_call)
        if wait > 0:
            _sleep(wait)
        body = {"model": self.judge["model"], "messages": messages}
        if temperature is not None:
            body["temperature"] = temperature
        if max_tokens is not None:
            body["max_tokens"] = int(max_tokens)
        body.update(self.judge.get("extra_body") or {})
        t0 = time.perf_counter()
        try:
            resp = self.http.post(self.url, json=body)
        finally:
            self._last_call = time.monotonic()
        latency = time.perf_counter() - t0
        out = {
            "http_status": resp.status_code,
            "latency_s": round(latency, 4),
            "rate_limit_headers": {k.lower(): v for k, v in resp.headers.items() if RATE_LIMIT_HEADER_RE.search(k)},
            "usage": None, "model_reported": None, "content": None, "finish_reason": None,
            "response_error": None,
        }
        try:
            data = resp.json()
        except ValueError:
            out["response_error"] = f"non-JSON body: {resp.text[:300]!r}"
            return out
        if resp.status_code != 200:
            out["response_error"] = json.dumps(data)[:500]
            return out
        out["usage"] = data.get("usage") if isinstance(data, dict) else None
        out["model_reported"] = data.get("model") if isinstance(data, dict) else None
        try:
            choice = data["choices"][0]
            out["finish_reason"] = choice.get("finish_reason")
            out["content"] = choice["message"]["content"]
        except (KeyError, IndexError, TypeError, AttributeError):
            out["response_error"] = "response missing choices[0].message.content"
        return out

    def post_with_retry(self, messages, temperature, max_tokens) -> dict:
        """Retry transport errors and 429/5xx with backoff; raise RunInterrupted after."""
        last = None
        for attempt in range(HTTP_RETRIES + 1):
            try:
                res = self.post(messages, temperature, max_tokens)
            except httpx.TransportError as e:
                last = {"error": f"{type(e).__name__}: {e}"}
                delay = 2.0 * 2 ** attempt
            else:
                if res["http_status"] == 200:
                    return res
                last = res
                if res["http_status"] not in RETRYABLE_STATUS:
                    raise RunInterrupted(f"HTTP {res['http_status']} (not retryable): {res['response_error']}")
                try:
                    delay = float(res["rate_limit_headers"].get("retry-after"))
                except (TypeError, ValueError):
                    delay = 2.0 * 2 ** attempt
            if attempt < HTTP_RETRIES:
                _sleep(min(delay, MAX_BACKOFF_S))
        raise RunInterrupted(f"gave up after {HTTP_RETRIES + 1} attempts; last: {json.dumps(last)[:500]}")


def _nvidia_smi(field: str) -> int | None:
    """One integer MiB field for the first GPU, or None if nvidia-smi is absent/fails."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, f"--query-gpu={field}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
        return int(out.strip().splitlines()[0])
    except (subprocess.SubprocessError, ValueError, IndexError, OSError):
        return None


def gpu_used_mib() -> int | None:
    """Whole-GPU memory in use (not per-process)."""
    return _nvidia_smi("memory.used")


def gpu_total_mib() -> int | None:
    return _nvidia_smi("memory.total")


# ---------------------------------------------------------------- freeze


def verify_frozen(paths: Paths) -> dict:
    if not paths.frozen.exists():
        raise ProbeError(
            "FROZEN.json not found. Labels and thresholds must be written and frozen "
            "before any judge call: run `freeze` first."
        )
    frozen = json.loads(paths.frozen.read_text(encoding="utf-8"))
    expected = {paths.rel(p) for p in paths.frozen_inputs()}
    recorded = set(frozen.get("files", {}))
    problems = []
    if expected != recorded:
        problems.append(f"FROZEN.json covers {sorted(recorded)}, expected {sorted(expected)}")
    for rel, sha in frozen.get("files", {}).items():
        p = paths.root / rel
        if not p.exists():
            problems.append(f"{rel}: missing")
        elif file_sha256(p) != sha:
            problems.append(f"{rel}: changed since freeze")
    if problems:
        raise ProbeError(
            "frozen inputs do not match FROZEN.json; refusing:\n  - " + "\n  - ".join(problems)
            + "\nNever edit a frozen input after freeze. If a threshold was wrong, add a new "
              "entry (e.g. L1b) in a new probe version and keep the old one visible."
        )
    if frozen.get("script_sha256") != script_sha256():
        warn("ledger_judge_probe.py changed since freeze; the report records both hashes.")
    return frozen


def cmd_freeze(paths: Paths) -> int:
    if paths.calls.exists():
        raise ProbeError(f"{paths.rel(paths.calls)} exists: judge calls have already been made. Refusing to freeze.")
    loaded = load_all(paths)
    for w in loaded["warnings"]:
        warn(w)
    frozen = {
        "frozen_at_utc": utc_now(),
        "note": "SHA-256 of each input with CRLF normalised to LF. `run` and `report` refuse on any mismatch.",
        "files": {paths.rel(p): file_sha256(p) for p in paths.frozen_inputs()},
        "script_sha256": script_sha256(),
        "n_turns": len(loaded["turns"]),
    }
    paths.frozen.write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")
    print(f"froze {len(frozen['files'])} files, {frozen['n_turns']} turns -> {paths.rel(paths.frozen)}")
    return EXIT_OK


# ---------------------------------------------------------------- run


def judge_turns(turns: list[dict], judge: dict) -> list[dict]:
    """The turns this judge scores: all of them, or only those whose source is listed."""
    srcs = judge.get("sources")
    return list(turns) if srcs is None else [t for t in turns if t["source"] in srcs]


def plan_keys(turns: list[dict], cfg: dict, judge_names: list[str]):
    n_a = cfg["runs"]["condition_a"]
    n_b = cfg["runs"]["condition_b_per_paraphrase"]
    judges = {j["name"]: j for j in cfg["judges"]}
    for judge in judge_names:
        for t in judge_turns(turns, judges[judge]):
            for s in SCORERS:
                for r in range(n_a):
                    yield (judge, t["id"], s, "A", "canonical", r)
                for p in PARAPHRASES:
                    for r in range(n_b):
                        yield (judge, t["id"], s, "B", p, r)


def key_str(key: tuple) -> str:
    return "|".join(str(k) for k in key)


def read_calls(paths: Paths) -> tuple[list[dict], int]:
    """Return (records, n_unreadable_lines). A crash mid-write leaves one bad line."""
    if not paths.calls.exists():
        return [], 0
    recs, bad = [], 0
    for line in paths.calls.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            recs.append(json.loads(line))
        except json.JSONDecodeError:
            bad += 1
    return recs, bad


def append_record(paths: Paths, rec: dict) -> None:
    paths.results.mkdir(parents=True, exist_ok=True)
    with open(paths.calls, "a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":  # previous write was torn; keep it, start a new line
                f.seek(0, os.SEEK_END)
                f.write(b"\n")
        f.seek(0, os.SEEK_END)
        f.write((json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())


def cmd_run(paths: Paths, only_judge: str | None = None, transport=None) -> int:
    verify_frozen(paths)
    loaded = load_all(paths)
    cfg = loaded["cfg"]
    for w in loaded["warnings"]:
        warn(w)
    judges = {j["name"]: j for j in cfg["judges"]}
    if only_judge is not None and only_judge not in judges:
        raise ProbeError(f"unknown judge {only_judge!r}; configured: {sorted(judges)}")
    names = [only_judge] if only_judge else list(judges)
    turns = {t["id"]: t for t in loaded["turns"]}

    recs, bad = read_calls(paths)
    if bad:
        warn(f"{bad} unreadable line(s) in calls.jsonl (torn write); those calls will be redone")
    done = {r["key"] for r in recs if r.get("status") in COMPLETED}
    planned = list(plan_keys(loaded["turns"], cfg, names))
    todo = [k for k in planned if key_str(k) not in done]
    print(f"{len(planned) - len(todo)}/{len(planned)} calls already complete; {len(todo)} to go")

    frozen_sha = file_sha256(paths.frozen)
    script_sha = script_sha256()
    clients: dict[str, JudgeClient] = {}
    truncated = 0
    try:
        for i, key in enumerate(todo, 1):
            judge_name, turn_id, scorer, cond, variant, run_idx = key
            judge = judges[judge_name]
            if judge_name not in clients:
                clients[judge_name] = JudgeClient(judge, cfg["timeout_s"], transport)
            client = clients[judge_name]
            messages = [{"role": "user", "content": render(loaded["prompts"][(scorer, variant)], turns[turn_id])}]
            base = {
                "schema": 1, "key": key_str(key), "judge": judge_name, "model": judge["model"],
                "turn_id": turn_id, "scorer": scorer, "condition": cond, "paraphrase": variant,
                "run_idx": run_idx, "temperature": cfg["shipping_temperature"],
                "constrained_decoding": judge["constrained_decoding"],
                "frozen_sha256": frozen_sha, "script_sha256": script_sha,
            }
            attempts = []
            value = None
            # One retry on parse failure, with the identical prompt. Both attempts are logged.
            for _ in range(2):
                try:
                    res = client.post_with_retry(messages, cfg["shipping_temperature"], cfg["max_tokens"])
                except RunInterrupted as e:
                    append_record(paths, {**base, "status": "http_error", "error": str(e),
                                          "attempts": attempts, "ts_utc": utc_now()})
                    print(f"\nINTERRUPTED at {key_str(key)}: {e}\n"
                          f"Completed calls are saved; rerun `run` to resume.", file=sys.stderr)
                    return EXIT_INTERRUPTED
                if judge.get("vram_probe"):
                    res["gpu_used_mib"] = gpu_used_mib()
                if res["finish_reason"] == "length":
                    truncated += 1
                    if truncated == 1:
                        warn(f"{key_str(key)}: finish_reason=length (output truncated at max_tokens). "
                             "Raise max_tokens or disable thinking; counted in the report.")
                if res["response_error"] is None:
                    value, err = parse_judgement(res["content"])
                else:
                    value, err = None, res["response_error"]
                res["parse_error"] = err
                attempts.append(res)
                if value is not None:
                    break
            append_record(paths, {
                **base, "status": "ok" if value else "parse_failure",
                "score": value["score"] if value else None,
                "rationale": value["rationale"] if value else None,
                "low_confidence": value["low_confidence"] if value else None,
                "attempts": attempts, "ts_utc": utc_now(),
            })
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)}")
    finally:
        for c in clients.values():
            c.close()
        if truncated:
            warn(f"{truncated} attempt(s) this run ended with finish_reason=length (truncated).")
    print("run complete" if todo else "nothing to do")
    return EXIT_OK


# ---------------------------------------------------------------- check


def assess_vram(before, after, total, model_size_mib) -> dict:
    """Observed GPU memory around the first call, plus a spill heuristic."""
    out = {"before_mib": before, "after_mib": after, "total_mib": total,
           "delta_mib": None, "model_size_mib": model_size_mib, "warnings": []}
    if before is None:
        out["warnings"].append("VRAM not measured: nvidia-smi unavailable or failed")
        return out
    if after is None:
        out["warnings"].append("VRAM after load not measured: the call failed before the model loaded")
        return out
    out["delta_mib"] = delta = after - before
    if model_size_mib is None:
        out["warnings"].append("model_size_mib not set in config.yaml; spill check skipped")
    elif delta < SPILL_RATIO * model_size_mib:
        out["warnings"].append(
            f"POSSIBLE SPILL TO SYSTEM RAM: GPU memory rose {delta} MiB on load, below "
            f"{SPILL_RATIO:.0%} of model_size_mib ({model_size_mib} MiB). If the model was already "
            "loaded before `check`, the rise understates its footprint: unload it and re-run `check`.")
    return out


def _print_exchange(res: dict, label: str = "") -> list[str]:
    p = f"  {label}" if label else "  "
    print(f"{p}http_status:        {res['http_status']}")
    print(f"{p}latency_s:          {res['latency_s']}")
    print(f"{p}model_reported:     {res['model_reported']}")
    print(f"{p}finish_reason:      {res['finish_reason']}")
    print(f"{p}usage:              {res['usage']}")
    print(f"{p}rate-limit headers: {res['rate_limit_headers'] or 'none returned'}")
    print(f"{p}content:            {str(res['content'])[:200]!r}")
    if res["response_error"]:
        print(f"{p}response_error:     {res['response_error']}")
    if res["finish_reason"] == "length":
        return ["TRUNCATED: finish_reason=length. Raise max_tokens, or disable thinking on reasoning models."]
    return []


def cmd_check(paths: Paths, transport=None) -> int:
    cfg = load_yaml(paths.config)
    for w in validate_config(cfg, for_check=True):
        warn(w)
    paths.results.mkdir(parents=True, exist_ok=True)
    failed = 0
    for judge in cfg["judges"]:
        mode = judge["constrained_decoding"]
        print(f"\n== {judge['name']} ({judge['model']} @ {judge['base_url']}) constrained_decoding={mode}")
        row = {"ts_utc": utc_now(), "judge": judge["name"], "model": judge["model"],
               "base_url": judge["base_url"], "constrained_decoding": mode}
        warnings_ = []
        vram_on = bool(judge.get("vram_probe"))
        before = gpu_used_mib() if vram_on else None
        after = probe_res = None
        try:
            client = JudgeClient(judge, cfg["timeout_s"], transport)
            try:
                # No temperature is sent: check must not choose one.
                res = client.post([{"role": "user", "content": CHECK_PROMPT}], None, cfg["max_tokens"])
                after = gpu_used_mib() if vram_on else None
                if mode != "none":
                    probe_res = client.post([{"role": "user", "content": CONSTRAINT_PROBE_PROMPT}],
                                            None, cfg["max_tokens"])
            finally:
                client.close()
        except (ProbeError, httpx.TransportError) as e:
            row["error"] = f"{type(e).__name__}: {e}"
            print(f"  error: {row['error']}")
            failed += 1
        else:
            row.update(res)
            warnings_ += _print_exchange(res)
            if res["http_status"] != 200:
                failed += 1
            if probe_res is not None:
                print(f"  -- constraint probe ({CONSTRAINT_PROBE_PROMPT!r})")
                warnings_ += _print_exchange(probe_res, "   ")
                try:
                    is_json = isinstance(json.loads(probe_res["content"] or ""), dict)
                except json.JSONDecodeError:
                    is_json = False
                matches_schema = parse_judgement(probe_res["content"])[0] is not None
                if probe_res["http_status"] != 200:
                    verdict = f"COULD NOT TEST: the probe request failed (HTTP {probe_res['http_status']})"
                    warnings_.append(f"constrained_decoding={mode} declared but {verdict}")
                    failed += 1
                elif matches_schema:
                    verdict = "honored: reply matched the judgement schema despite a non-JSON instruction"
                elif is_json:
                    verdict = "honored (JSON only): reply was a JSON object but not the judgement schema"
                else:
                    verdict = "NOT HONORED: reply was not JSON; constrained decoding is not in effect"
                    warnings_.append(f"constrained_decoding={mode} declared but {verdict}")
                    failed += 1
                print(f"  constraint:         {verdict}")
                row["constraint_probe"] = {**probe_res, "verdict": verdict}
        if vram_on:
            v = assess_vram(before, after, gpu_total_mib(), judge.get("model_size_mib"))
            row["vram"] = v
            print(f"  VRAM (whole GPU):   before {v['before_mib']} MiB -> after {v['after_mib']} MiB "
                  f"(delta {v['delta_mib']}, total {v['total_mib']}, model_size_mib {v['model_size_mib']})")
            warnings_ += v["warnings"]
        for w in warnings_:
            warn(f"{judge['name']}: {w}")
        row["warnings"] = warnings_
        with open(paths.check_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"\nlogged to {paths.rel(paths.check_log)}")
    return EXIT_OK if failed == 0 else EXIT_REFUSED


# ---------------------------------------------------------------- metrics


def sd(xs, ddof: int) -> float:
    return float(np.std(np.asarray(xs, dtype=float), ddof=ddof)) if len(xs) > ddof else math.nan


def nanmean_or_nan(xs) -> float:
    v = [x for x in xs if not math.isnan(x)]
    return float(np.mean(v)) if v else math.nan


def distribution(values: list[float], kill: float) -> dict:
    v = [x for x in values if not math.isnan(x)]
    if not v:
        return {"n": 0, "mean": math.nan, "median": math.nan, "p90": math.nan,
                "max": math.nan, "frac_above_kill": math.nan}
    a = np.asarray(v)
    return {"n": len(v), "mean": float(a.mean()), "median": float(np.median(a)),
            "p90": float(np.percentile(a, 90)), "max": float(a.max()),
            "frac_above_kill": float((a > kill).mean())}


def not_unanimous(scores: list[float], threshold: float) -> bool:
    return len({s >= threshold for s in scores}) > 1


def accuracy(pred, gold) -> float:
    pred, gold = np.asarray(pred), np.asarray(gold)
    return float((pred == gold).mean()) if len(gold) else math.nan


def cohen_kappa(a, b) -> float:
    """Binary Cohen's kappa. nan when chance agreement is 1 (undefined)."""
    a, b = np.asarray(a, dtype=int), np.asarray(b, dtype=int)
    if len(a) == 0:
        return math.nan
    po = float((a == b).mean())
    pa, pb = a.mean(), b.mean()
    pe = float(pa * pb + (1 - pa) * (1 - pb))
    return math.nan if pe == 1 else (po - pe) / (1 - pe)


def spearman(x, y) -> float:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # constant input -> nan, reported as n/a
        return float(stats.spearmanr(x, y).statistic)


def percentile_ci(values, ci: float) -> tuple[float, float]:
    tail = (1 - ci) / 2 * 100
    lo, hi = np.percentile(np.asarray(values, dtype=float), [tail, 100 - tail])
    return float(lo), float(hi)


def bootstrap_ci(stat, arrays, *, resamples: int, seed: int, ci: float) -> dict:
    """Percentile bootstrap over paired rows. Resamples where the statistic is
    undefined (nan) are dropped and counted, never silently imputed."""
    arrays = [np.asarray(a) for a in arrays]
    n = len(arrays[0])
    if n == 0:
        return {"lo": math.nan, "hi": math.nan, "undefined_resamples": resamples}
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(resamples):
        idx = rng.integers(0, n, n)
        vals.append(stat(*[a[idx] for a in arrays]))
    finite = [v for v in vals if not math.isnan(v)]
    if not finite:
        return {"lo": math.nan, "hi": math.nan, "undefined_resamples": resamples}
    lo, hi = percentile_ci(finite, ci)
    return {"lo": lo, "hi": hi, "undefined_resamples": resamples - len(finite)}


def band(sigma: float, target: float, kill: float) -> str:
    if math.isnan(sigma):
        return "INSUFFICIENT DATA"
    if sigma <= target:
        return "PASS"
    return "AMBER" if sigma <= kill else "FIRE"


def scorer_metrics(recs: list[dict], turn_ids: list[str], labels: dict, scorer: str, th: dict) -> dict:
    l1, agr = th["L1"], th["agreement"]
    ddof, kill, thr = l1["sigma_ddof"], l1["kill_sigma"], th["pass_threshold"]
    ok = [r for r in recs if r["status"] == "ok"]
    a = {t: [r["score"] for r in ok if r["turn_id"] == t and r["condition"] == "A"] for t in turn_ids}
    b = {t: {p: [r["score"] for r in ok if r["turn_id"] == t and r["paraphrase"] == p] for p in PARAPHRASES}
         for t in turn_ids}
    pooled_b = {t: [s for p in PARAPHRASES for s in b[t][p]] for t in turn_ids}
    # A turn is "low confidence" when at least half of its parsed condition-A runs said so.
    # ("Any run" would flag nearly every turn at 10 runs and leave no comparison group.)
    lc_flags = {t: [r["low_confidence"] for r in ok if r["turn_id"] == t and r["condition"] == "A"]
                for t in turn_ids}
    lowconf_a = {t: bool(lc_flags[t]) and sum(lc_flags[t]) >= len(lc_flags[t]) / 2 for t in turn_ids}

    sig_a = {t: sd(a[t], ddof) for t in turn_ids}
    sig_b_pooled = {t: sd(pooled_b[t], ddof) for t in turn_ids}
    sig_b_between = {t: sd([float(np.mean(b[t][p])) for p in PARAPHRASES if b[t][p]], ddof) for t in turn_ids}
    sig_b_within = {t: nanmean_or_nan([sd(b[t][p], ddof) for p in PARAPHRASES]) for t in turn_ids}

    flips_a = [not_unanimous(a[t], thr) for t in turn_ids if len(a[t]) >= 2]
    flips_b = [not_unanimous(pooled_b[t], thr) for t in turn_ids if len(pooled_b[t]) >= 2]

    n_calls = len(recs)
    n_fail = sum(1 for r in recs if r["status"] == "parse_failure")
    sig_lc = [sig_a[t] for t in turn_ids if lowconf_a[t]]
    sig_nlc = [sig_a[t] for t in turn_ids if not lowconf_a[t]]

    # Agreement: per-turn mean of condition A (canonical prompt, shipping temperature),
    # against this scorer's own label field.
    field = LABEL_FIELD[scorer]
    rows = [(float(np.mean(a[t])), 1 if labels[t][field] else 0) for t in turn_ids if a[t]]
    means = np.array([r[0] for r in rows])
    gold = np.array([r[1] for r in rows], dtype=int)
    pred = (means >= thr).astype(int)
    boot = dict(resamples=agr["bootstrap_resamples"], seed=agr["bootstrap_seed"], ci=agr["ci"])

    def acc_stat(m, g):
        return accuracy((m >= thr).astype(int), g)

    def kappa_stat(m, g):
        return cohen_kappa((m >= thr).astype(int), g)

    return {
        "sigma_A": distribution(list(sig_a.values()), kill),
        "sigma_B_pooled": distribution(list(sig_b_pooled.values()), kill),
        "sigma_B_between_paraphrase_means": distribution(list(sig_b_between.values()), kill),
        "sigma_B_within_paraphrase": distribution(list(sig_b_within.values()), kill),
        "turns_excluded_from_sigma_A": [t for t in turn_ids if math.isnan(sig_a[t])],
        "verdict_flip_rate_A": float(np.mean(flips_a)) if flips_a else math.nan,
        "verdict_flip_rate_B": float(np.mean(flips_b)) if flips_b else math.nan,
        "calls": n_calls,
        "parse_failures": n_fail,
        "parse_failure_rate": n_fail / n_calls if n_calls else math.nan,
        "calls_needing_retry": sum(1 for r in recs if len(r["attempts"]) > 1),
        "low_confidence_rate": sum(1 for r in ok if r["low_confidence"]) / len(ok) if ok else math.nan,
        "mean_sigma_A_turns_with_low_confidence": nanmean_or_nan(sig_lc),
        "mean_sigma_A_turns_without_low_confidence": nanmean_or_nan(sig_nlc),
        "n_turns_low_confidence": len(sig_lc),
        "agreement": {
            "label_field": field,
            "n": len(rows),
            "labels_true": int(gold.sum()),
            "accuracy": {"value": accuracy(pred, gold), **bootstrap_ci(acc_stat, [means, gold], **boot)},
            "cohen_kappa": {"value": cohen_kappa(pred, gold), **bootstrap_ci(kappa_stat, [means, gold], **boot)},
            "spearman_rho": {"value": spearman(means, gold), **bootstrap_ci(spearman, [means, gold], **boot)},
        },
        "per_turn": {t: {"sigma_A": sig_a[t], "sigma_B_pooled": sig_b_pooled[t],
                         "sigma_B_between": sig_b_between[t],
                         "mean_A": float(np.mean(a[t])) if a[t] else math.nan,
                         "n_A": len(a[t]), field: labels[t][field]} for t in turn_ids},
    }


def judge_cost(recs: list[dict], judge: dict, max_tokens: int) -> dict:
    atts = [a for r in recs for a in r["attempts"]]
    prompt_tokens = [(a.get("usage") or {}).get("prompt_tokens") for a in atts]
    prompt_tokens = [p for p in prompt_tokens if isinstance(p, int)]
    cw = judge.get("context_window")
    pt = sum(prompt_tokens)
    ct = sum((a.get("usage") or {}).get("completion_tokens") or 0 for a in atts)
    pi, po = judge.get("price_per_1m_input_usd"), judge.get("price_per_1m_output_usd")
    usd = pt / 1e6 * pi + ct / 1e6 * po if pi is not None and po is not None else None
    vram = [a["gpu_used_mib"] for a in atts if a.get("gpu_used_mib") is not None]
    ts = sorted(r["ts_utc"] for r in recs)
    return {
        "http_attempts": len(atts), "prompt_tokens": pt, "completion_tokens": ct,
        "attempts_without_usage": sum(1 for a in atts if not a.get("usage")),
        "usd": usd, "usd_note": None if usd is not None else "UNVERIFIED: no price in config.yaml",
        "sum_latency_s": round(sum(a.get("latency_s") or 0 for a in atts), 2),
        "first_call_utc": ts[0] if ts else None, "last_call_utc": ts[-1] if ts else None,
        "peak_gpu_used_mib": max(vram) if vram else None,
        "models_reported": sorted({str(a.get("model_reported")) for a in atts}),
        "finish_reasons": dict(sorted(Counter(str(a.get("finish_reason")) for a in atts).items())),
        "truncated_attempts": sum(1 for a in atts if a.get("finish_reason") == "length"),
        # A server may silently cut a prompt that does not fit its context window,
        # and the judge cannot say so. Flag any call whose prompt + max_tokens exceeds it.
        "context_window": cw,
        "max_prompt_tokens": max(prompt_tokens) if prompt_tokens else None,
        "attempts_over_context": (sum(1 for p in prompt_tokens if p + max_tokens > cw)
                                  if cw is not None else None),
    }


# ---------------------------------------------------------------- report


def _f(x, nd=3) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x:.{nd}f}" if isinstance(x, float) else str(x)


def _ci(m: dict) -> str:
    return f"{_f(m['value'])} [{_f(m['lo'])}, {_f(m['hi'])}]"


def _json_safe(x):
    """NaN is not valid JSON; write null instead."""
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    return x


def verdicts(per: dict, n_calls: int, l1: dict) -> dict:
    """G1 verdicts from sigma and parse-failure counts only.

    Agreement with labels is deliberately not an input: it is report-only and must
    never move a verdict. Judge level = worst of {sigma_A, sigma_B} x both scorers
    (the pre-registered gate); per-scorer verdicts are reported alongside it.
    """
    target, kill, ceiling = l1["target_sigma"], l1["kill_sigma"], l1["max_parse_failure_rate"]

    def worst_of(values):
        return math.nan if any(math.isnan(v) for v in values) else max(values)

    scorer_verdicts = {}
    for s in SCORERS:
        c = {m: per[s][m]["mean"] for m in ("sigma_A", "sigma_B_pooled")}
        w = worst_of(list(c.values()))
        b = band(w, target, kill)
        pf = per[s]["parse_failure_rate"]
        scorer_verdicts[s] = {"checks": c, "worst_sigma": w, "sigma_band": b, "parse_failure_rate": pf,
                              "verdict": "INVALID" if pf > ceiling else b}
    checks = {f"{s}.{m}": per[s][m]["mean"] for s in SCORERS for m in ("sigma_A", "sigma_B_pooled")}
    worst = worst_of(list(checks.values()))
    pf_rate = sum(per[s]["parse_failures"] for s in SCORERS) / n_calls if n_calls else math.nan
    sigma_band = band(worst, target, kill)
    return {"gate_checks": checks, "worst_sigma": worst, "sigma_band": sigma_band,
            "parse_failure_rate": pf_rate,
            "verdict": "INVALID" if pf_rate > ceiling else sigma_band,
            "scorer_verdicts": scorer_verdicts}


def cmd_report(paths: Paths) -> int:
    frozen = verify_frozen(paths)
    loaded = load_all(paths)
    cfg, th, turns, labels = loaded["cfg"], loaded["th"], loaded["turns"], loaded["labels"]
    turn_ids = [t["id"] for t in turns]
    names = [j["name"] for j in cfg["judges"]]

    recs, bad = read_calls(paths)
    completed = {}
    for r in recs:
        if r.get("status") in COMPLETED:
            if r["key"] in completed:
                raise ProbeError(f"duplicate completed record for {r['key']}; calls.jsonl is inconsistent")
            completed[r["key"]] = r
    missing = [key_str(k) for k in plan_keys(turns, cfg, names) if key_str(k) not in completed]
    if missing:
        raise ProbeError(f"run is not complete: {len(missing)} call(s) missing (e.g. {missing[0]}). "
                         f"Finish `run` before `report`.")

    l1 = th["L1"]
    out = {"generated_utc": utc_now(), "frozen_at_utc": frozen["frozen_at_utc"],
           "frozen_sha256": file_sha256(paths.frozen),
           "script_sha256_at_freeze": frozen["script_sha256"], "script_sha256_now": script_sha256(),
           "scope": "2 of 4 Ledger scorers (task_completion, groundedness). Tool-call correctness and "
                    "path efficiency are programmatic (sigma = 0 by construction) and were not probed.",
           "n_turns": len(turns),
           "sources": {s: sum(1 for t in turns if t["source"] == s) for s in sorted({t["source"] for t in turns})},
           "thresholds": th, "shipping_temperature": cfg["shipping_temperature"],
           "agent_model": cfg["agent_model"], "labeller": cfg["labeller"],
           "warnings": list(loaded["warnings"]),
           "unreadable_log_lines": bad,
           "http_error_records": sum(1 for r in recs if r.get("status") == "http_error"),
           "judges": {}}

    records_by_judge = {}
    for j in cfg["judges"]:
        jids = [t["id"] for t in judge_turns(turns, j)]
        jr = [completed[key_str(k)] for k in plan_keys(turns, cfg, [j["name"]])]
        records_by_judge[j["name"]] = jr
        per = {s: scorer_metrics([r for r in jr if r["scorer"] == s], jids, labels, s, th) for s in SCORERS}
        out["judges"][j["name"]] = {
            "model": j["model"], "base_url": j["base_url"],
            "sources": j.get("sources"), "turn_ids": jids, "n_turns": len(jids),
            # From the call-log rows, i.e. what each call actually recorded.
            "constrained_decoding": sorted({str(r.get("constrained_decoding")) for r in jr}),
            **verdicts(per, len(jr), l1),
            "scorers": per, "cost": judge_cost(jr, j, cfg["max_tokens"]),
        }
    out["all_judges_fire"] = all(v["sigma_band"] == "FIRE" for v in out["judges"].values())
    out["judges_saw_same_turns"] = len({tuple(v["turn_ids"]) for v in out["judges"].values()}) == 1

    # Like-for-like comparison: every judge re-measured on only the turns all of them saw.
    common = [tid for tid in turn_ids if all(tid in v["turn_ids"] for v in out["judges"].values())]
    out["common_subset"] = {"turn_ids": common, "n_turns": len(common), "judges": {}}
    if len(names) > 1 and common:
        common_set = set(common)
        for name, jr in records_by_judge.items():
            jr_c = [r for r in jr if r["turn_id"] in common_set]
            per_c = {s: scorer_metrics([r for r in jr_c if r["scorer"] == s], common, labels, s, th)
                     for s in SCORERS}
            out["common_subset"]["judges"][name] = {**verdicts(per_c, len(jr_c), l1), "scorers": per_c}

    paths.results.mkdir(parents=True, exist_ok=True)
    paths.report_json.write_text(json.dumps(_json_safe(out), indent=2) + "\n", encoding="utf-8")
    paths.report_md.write_text(render_report_md(out), encoding="utf-8")
    print(f"wrote {paths.rel(paths.report_md)} and {paths.rel(paths.report_json)}")
    for name, v in out["judges"].items():
        per_s = ", ".join(f"{s} {sv['verdict']}" for s, sv in v["scorer_verdicts"].items())
        print(f"  {name}: {v['verdict']} on {v['n_turns']} turns (worst sigma {_f(v['worst_sigma'])}; {per_s})")
    return EXIT_OK


def render_report_md(r: dict) -> str:
    l1, agr = r["thresholds"]["L1"], r["thresholds"]["agreement"]
    L = [
        "# Ledger P0 — judge probe report", "",
        f"Generated {r['generated_utc']} · inputs frozen {r['frozen_at_utc']} · "
        f"FROZEN.json sha256 `{r['frozen_sha256'][:16]}…`", "",
        f"> **Scope:** {r['scope']}", "",
        f"Turns: **{r['n_turns']}** · sources: {', '.join(f'{k}={v}' for k, v in r['sources'].items())} · "
        f"shipping temperature: **{r['shipping_temperature']}** · agent model: `{r['agent_model']}`", "",
    ]
    if r["script_sha256_at_freeze"] != r["script_sha256_now"]:
        L += ["> [!warning] `ledger_judge_probe.py` changed after freeze "
              f"(`{r['script_sha256_at_freeze'][:12]}` → `{r['script_sha256_now'][:12]}`).", ""]
    for w in r["warnings"]:
        L += [f"> [!danger] {w}", ""]
    labels_disclosure = None
    if r["labeller"].strip().lower() != "owner":
        labels_disclosure = (f"**Labels written by {r['labeller']}, not the owner.** The agreement numbers are "
                             "AI-vs-AI and are not evidence that the judge agrees with a human. "
                             "σ and the G1 verdict do not use labels and are unaffected.")
        L += [f"> [!danger] {labels_disclosure}", ""]
    if r["unreadable_log_lines"] or r["http_error_records"]:
        L += [f"Log notes: {r['unreadable_log_lines']} unreadable line(s); {r['http_error_records']} "
              "interrupted-call record(s) (retried on resume, not counted as data).", ""]

    L += ["## Turns each judge saw", "",
          "| Judge | Source filter | Turns | Turn ids (last 12 chars) |", "|---|---|---|---|"]
    for name, j in r["judges"].items():
        filt = "all turns" if j["sources"] is None else ", ".join(j["sources"])
        L.append(f"| {name} | {filt} | {j['n_turns']} | {', '.join(t[-12:] for t in j['turn_ids'])} |")
    L.append("")
    if not r["judges_saw_same_turns"]:
        L += ["> [!warning] **The judges saw different turn sets.** Each judge's verdict below is on its "
              "own set. Compare judges like for like only in the *Common-subset comparison* section.", ""]

    L += ["## G1 verdict (pre-registered)", "",
          f"Headline: mean per-turn σ_A. Co-equal check: mean per-turn pooled σ_B. Judge verdict = worst of "
          f"both checks across both scorers (the gate). PASS ≤ {l1['target_sigma']} · AMBER ≤ "
          f"{l1['kill_sigma']} · FIRE > {l1['kill_sigma']}. INVALID if parse-failure rate > "
          f"{l1['max_parse_failure_rate']}. σ uses ddof={l1['sigma_ddof']}. "
          "Agreement with labels is report-only and never enters any verdict.", "",
          "| Judge | Model | Turns | Constrained decoding | TC σ_A | TC σ_B | GR σ_A | GR σ_B | Parse fail | Truncated | σ band | **Verdict** |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, j in r["judges"].items():
        c = j["gate_checks"]
        L.append(f"| {name} | `{j['model']}` | {j['n_turns']} | {', '.join(j['constrained_decoding'])} | "
                 f"{_f(c['task_completion.sigma_A'])} | "
                 f"{_f(c['task_completion.sigma_B_pooled'])} | {_f(c['groundedness.sigma_A'])} | "
                 f"{_f(c['groundedness.sigma_B_pooled'])} | {_f(j['parse_failure_rate'])} | "
                 f"{j['cost']['truncated_attempts']} | {j['sigma_band']} | **{j['verdict']}** |")
    L += ["", "Constrained decoding is as recorded on each call row (declared in config.yaml; "
              "`check` probes whether the server honours it). The parse-failure ceiling applies either way.", ""]

    L += ["### Per-scorer verdicts (reported alongside the judge verdict)", "",
          "| Judge | Scorer | σ_A | σ_B | Parse fail | σ band | Scorer verdict |", "|---|---|---|---|---|---|---|"]
    for name, j in r["judges"].items():
        for s, sv in j["scorer_verdicts"].items():
            L.append(f"| {name} | {s} | {_f(sv['checks']['sigma_A'])} | {_f(sv['checks']['sigma_B_pooled'])} | "
                     f"{_f(sv['parse_failure_rate'])} | {sv['sigma_band']} | **{sv['verdict']}** |")
    L.append("")
    if r["all_judges_fire"]:
        L += [f"> [!danger] Every judge FIRES: {ALL_JUDGES_FIRE_TEXT}", ""]

    cs = r["common_subset"]
    L += [f"## Common-subset comparison ({cs['n_turns']} turns seen by every judge)", ""]
    if not cs["judges"]:
        L += ["Not applicable: fewer than two judges, or no turn was seen by all of them.", ""]
    else:
        L += [f"Every judge re-measured on the same {cs['n_turns']} turns "
              f"({', '.join(t[-12:] for t in cs['turn_ids'])}). This is the like-for-like comparison; "
              "it does not replace each judge's pre-registered verdict above.", "",
              "| Judge | Scorer | σ_A | σ_B | Parse fail | Scorer verdict |", "|---|---|---|---|---|---|"]
        for name, cj in cs["judges"].items():
            for s, sv in cj["scorer_verdicts"].items():
                L.append(f"| {name} | {s} | {_f(sv['checks']['sigma_A'])} | "
                         f"{_f(sv['checks']['sigma_B_pooled'])} | {_f(sv['parse_failure_rate'])} | "
                         f"**{sv['verdict']}** |")
            L.append(f"| {name} | **judge (worst-of)** | | | {_f(cj['parse_failure_rate'])} | "
                     f"**{cj['verdict']}** |")
        L.append("")

    for name, j in r["judges"].items():
        tc, gr = j["scorers"]["task_completion"], j["scorers"]["groundedness"]

        def row(label, get):
            return f"| {label} | {get(tc)} | {get(gr)} |"

        L += [f"## Judge `{name}` — `{j['model']}`", "",
              "| Metric | task_completion | groundedness |", "|---|---|---|",
              row("σ_A mean (headline)", lambda m: _f(m["sigma_A"]["mean"])),
              row("σ_A median", lambda m: _f(m["sigma_A"]["median"])),
              row("σ_A p90", lambda m: _f(m["sigma_A"]["p90"])),
              row("σ_A max", lambda m: _f(m["sigma_A"]["max"])),
              row(f"fraction of turns σ_A > {l1['kill_sigma']}", lambda m: _f(m["sigma_A"]["frac_above_kill"])),
              row("σ_B pooled mean (co-equal check)", lambda m: _f(m["sigma_B_pooled"]["mean"])),
              row("σ_B between paraphrase means (prompt effect)",
                  lambda m: _f(m["sigma_B_between_paraphrase_means"]["mean"])),
              row("σ_B within paraphrase (sampling noise)", lambda m: _f(m["sigma_B_within_paraphrase"]["mean"])),
              row("verdict-flip rate, condition A", lambda m: _f(m["verdict_flip_rate_A"])),
              row("verdict-flip rate, condition B", lambda m: _f(m["verdict_flip_rate_B"])),
              row("parse failures / calls", lambda m: f"{m['parse_failures']}/{m['calls']}"),
              row("calls needing the parse retry", lambda m: m["calls_needing_retry"]),
              row("low_confidence rate", lambda m: _f(m["low_confidence_rate"])),
              row("mean σ_A, turns with ≥ half of A runs low_confidence (n turns)",
                  lambda m: f"{_f(m['mean_sigma_A_turns_with_low_confidence'])} ({m['n_turns_low_confidence']})"),
              row("mean σ_A, the other turns", lambda m: _f(m["mean_sigma_A_turns_without_low_confidence"])),
              ""]
        for s in SCORERS:
            if j["scorers"][s]["turns_excluded_from_sigma_A"]:
                L += [f"Turns excluded from {s} σ_A (fewer than 2 parsed scores): "
                      f"{j['scorers'][s]['turns_excluded_from_sigma_A']}", ""]

        L += ["### Agreement with blind labels — **early signal, not validation**", "",
              f"n = {tc['agreement']['n']} turns, one labeller. Each scorer is compared with its own label: "
              f"task_completion vs `{tc['agreement']['label_field']}`, groundedness vs "
              f"`{gr['agreement']['label_field']}` (definitions in LABELING.md). Predicted true = per-turn "
              f"mean of condition A ≥ {r['thresholds']['pass_threshold']}. Brackets: "
              f"{round(agr['ci'] * 100)}% percentile bootstrap CI "
              f"({agr['bootstrap_resamples']} resamples, seed {agr['bootstrap_seed']}). "
              "At this n the intervals are wide; this is an early signal, not validation.", ""]
        if labels_disclosure:
            L += [f"> [!danger] {labels_disclosure}", ""]
        L += [
              "| | task_completion | groundedness |", "|---|---|---|",
              row("label field", lambda m: f"`{m['agreement']['label_field']}`"),
              row("labels = true", lambda m: f"{m['agreement']['labels_true']}/{m['agreement']['n']}"),
              row("accuracy", lambda m: _ci(m["agreement"]["accuracy"])),
              row("Cohen's κ", lambda m: _ci(m["agreement"]["cohen_kappa"])),
              row("Spearman ρ (mean score vs label)", lambda m: _ci(m["agreement"]["spearman_rho"])),
              ""]
        undefined = [f"{s}.{m}: {j['scorers'][s]['agreement'][m]['undefined_resamples']}"
                     for s in SCORERS for m in ("accuracy", "cohen_kappa", "spearman_rho")
                     if j["scorers"][s]["agreement"][m]["undefined_resamples"]]
        if undefined:
            L += ["Bootstrap resamples where the statistic was undefined (dropped, not imputed): "
                  + ", ".join(undefined), ""]

        c = j["cost"]
        usd = _f(c["usd"], 4) if c["usd"] is not None else c["usd_note"]
        vram = f"{c['peak_gpu_used_mib']} MiB" if c["peak_gpu_used_mib"] is not None else "not sampled"
        L += ["### Cost", "",
              f"- HTTP attempts: {c['http_attempts']} · prompt tokens: {c['prompt_tokens']} · "
              f"completion tokens: {c['completion_tokens']} · attempts with no `usage` field: "
              f"{c['attempts_without_usage']}",
              f"- USD: {usd}",
              f"- Summed call latency: {c['sum_latency_s']} s · first call {c['first_call_utc']} · "
              f"last call {c['last_call_utc']}",
              f"- finish_reason counts: {c['finish_reasons']} · truncated (length): {c['truncated_attempts']}",
              f"- Largest prompt: {c['max_prompt_tokens']} tokens · context_window: {c['context_window']} · "
              f"attempts where prompt + max_tokens exceeds it (possible silent truncation): "
              f"{c['attempts_over_context'] if c['attempts_over_context'] is not None else 'not checked (context_window unset)'}",
              f"- Peak GPU memory in use (whole GPU, sampled after each call): {vram}",
              f"- Model name(s) reported by the server: {', '.join(f'`{m}`' for m in c['models_reported'])}", ""]

    sources = ", ".join(f"{k}={v}" for k, v in r["sources"].items())
    L += ["## Limits", "",
          f"- Turn sources, as recorded in turns.jsonl: {sources}. None of this is production traffic.",
          f"- One labeller ({r['labeller']}), so there is no inter-annotator agreement. "
          "Labels were frozen before any judge output existed.",
          "- n is small; per-turn σ from 10 runs is itself a noisy estimate.",
          "- Choosing the judge (ADR-006) and deciding G1 are the owner's calls, not this script's.", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- cli


def main(argv: list[str] | None = None, transport=None) -> int:
    ap = argparse.ArgumentParser(prog="ledger_judge_probe", description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent,
                    help="probe directory (default: this script's directory)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="ping each judge once and print what was observed")
    sub.add_parser("freeze", help="validate inputs and write FROZEN.json")
    p_run = sub.add_parser("run", help="score all turns (resumable)")
    p_run.add_argument("--judge", help="run only this judge")
    sub.add_parser("report", help="write results/report.md and report.json")
    args = ap.parse_args(argv)
    paths = Paths(args.root.resolve())
    try:
        if args.cmd == "check":
            return cmd_check(paths, transport)
        if args.cmd == "freeze":
            return cmd_freeze(paths)
        if args.cmd == "run":
            return cmd_run(paths, args.judge, transport)
        return cmd_report(paths)
    except ProbeError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
