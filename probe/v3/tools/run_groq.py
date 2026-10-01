"""Run the frozen v3 runner's `run --judge api` with Groq pacing added from outside (the script is not edited).

Wraps JudgeClient.post for the `api` judge only:
- >= 2.0 s between requests (30 requests/minute);
- 60 s sliding token window kept under TPM_BUDGET (Groq free tier reported 8,000 tokens/minute);
- at most DAY_CAP requests per UTC day (pre-registration section 5: 900), counting every HTTP request
  (retries included). The count is seeded from today's api attempts already in calls.jsonl plus SEED_EXTRA
  for check/pre-check calls made outside calls.jsonl. Reaching the cap raises the runner's RunInterrupted,
  which records one http_error row and exits; `run` resumes later.
"""
import collections, datetime as dt, json, sys, time
from pathlib import Path

V3 = Path(r"D:\PROJECTS\Ledger\probe\v3")
sys.path.insert(0, str(V3))
import ledger_judge_probe_v3 as p  # noqa: E402

MIN_GAP_S, TPM_BUDGET, EST_TOKENS, DAY_CAP, SEED_EXTRA = 2.0, 7600, 1300, 900, 10


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def _seed() -> int:
    n = 0
    for line in open(V3 / "results" / "calls.jsonl", encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r.get("judge") == "api" and str(r.get("ts_utc", "")).startswith(_today()):
                n += max(1, len(r.get("attempts") or []))
    return n + SEED_EXTRA


state = {"day": _today(), "count": _seed(), "last": 0.0, "window": collections.deque()}
print(f"[groq-pacer] day {state['day']} starting count {state['count']} (cap {DAY_CAP})", flush=True)
_orig = p.JudgeClient.post


def paced_post(self, messages, temperature=None, max_tokens=None):
    if self.judge.get("name") != "api":
        return _orig(self, messages, temperature, max_tokens)
    if _today() != state["day"]:
        state["day"], state["count"] = _today(), 0
    if state["count"] >= DAY_CAP:
        raise p.RunInterrupted(f"daily cap reached: {state['count']} Groq requests on {state['day']} UTC (cap {DAY_CAP})")
    while True:
        now = time.monotonic()
        while state["window"] and now - state["window"][0][0] > 60:
            state["window"].popleft()
        used = sum(t for _, t in state["window"])
        gap = MIN_GAP_S - (now - state["last"])
        if gap <= 0 and used + EST_TOKENS <= TPM_BUDGET:
            break
        time.sleep(max(gap, 0.5))
    state["count"] += 1
    state["last"] = time.monotonic()
    res = _orig(self, messages, temperature, max_tokens)
    u = res.get("usage") or {}
    tokens = u.get("total_tokens") or ((u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)) or EST_TOKENS
    state["window"].append((time.monotonic(), tokens))
    return res


p.JudgeClient.post = paced_post

# Owner rule (2026-10-02): an HTTP 400 json_validate_failed is a parse failure; a key gets ONE identical-prompt
# retry (= one resume). A key with two such 400s and no completed row is skipped (recorded, not re-sampled).
_400 = collections.Counter()
_completed = set()
for _line in open(V3 / "results" / "calls.jsonl", encoding="utf-8"):
    if _line.strip():
        _r = json.loads(_line)
        if _r.get("status") in ("ok", "parse_failure"):
            _completed.add(_r["key"])
        elif _r.get("status") == "http_error" and "json_validate_failed" in str(_r.get("error", "")):
            _400[_r["key"]] += 1
SKIP = {k for k, n in _400.items() if n >= 2 and k not in _completed}
print(f"[groq-pacer] skipping {len(SKIP)} key(s) with two 400s: {sorted(SKIP)}", flush=True)
_orig_plan = p.plan_keys


def plan_without_double_400(turns, cfg, names):
    return [k for k in _orig_plan(turns, cfg, names) if p.key_str(k) not in SKIP]


p.plan_keys = plan_without_double_400

if __name__ == "__main__":
    rc = p.main(["--root", str(V3), "run", "--judge", "api"])
    print(f"[groq-pacer] requests counted today {state['count']}", flush=True)
    sys.exit(rc)
