"""Guards, resume, parse-failure logging and an end-to-end dry run. No real network."""
from __future__ import annotations

import json
import re
from collections import Counter

import pytest
import yaml

import ledger_judge_probe as probe
from conftest import FAKE_KEY_ENV, fake_config, n_planned, write_config
from fake_judge import FakeJudge, serve


def cli(root, *args, transport=None) -> int:
    return probe.main(["--root", str(root), *args], transport=transport)


def calls(root) -> list[dict]:
    recs, _unreadable = probe.read_calls(probe.Paths(root))
    return recs


def completed(root) -> list[dict]:
    return [r for r in calls(root) if r["status"] in probe.COMPLETED]


# ---------------------------------------------------------------- freeze / run guards


def test_run_refuses_without_frozen(root, judge, capsys):
    assert cli(root, "run", transport=judge.transport()) == probe.EXIT_REFUSED
    assert "FROZEN.json not found" in capsys.readouterr().err
    assert judge.calls == 0
    assert not (root / "results" / "calls.jsonl").exists()


def test_freeze_writes_hashes(root):
    assert cli(root, "freeze") == 0
    frozen = json.loads((root / "FROZEN.json").read_text(encoding="utf-8"))
    assert set(frozen["files"]) == {
        "config.yaml", "thresholds.yaml", "data/turns.jsonl", "data/labels.jsonl", "LABELING.md",
        *(f"prompts/{s}.{v}.txt" for s in probe.SCORERS for v in probe.VARIANTS)}
    assert frozen["n_turns"] == 4


@pytest.mark.parametrize("mutate,needle", [
    (lambda rows: rows[:-1], "turns without a label"),
    (lambda rows: rows + [{"id": "FAKE-99", "task_completed": True, "grounded": True}],
     "labels for ids not in turns.jsonl"),
    (lambda rows: rows + [rows[0]], "duplicate label"),
    (lambda rows: [{k: v for k, v in rows[0].items() if k != "grounded"}] + rows[1:], "missing grounded"),
    (lambda rows: [{k: v for k, v in rows[0].items() if k != "task_completed"}] + rows[1:],
     "missing task_completed"),
    (lambda rows: [{**rows[0], "grounded": "pass"}] + rows[1:], "grounded must be true or false"),
    (lambda rows: [{**rows[0], "task_completed": 1}] + rows[1:], "task_completed must be true or false"),
    (lambda rows: [{**rows[0], "note": "hmm"}] + rows[1:], "unexpected keys ['note']"),
    (lambda rows: [{"id": r["id"], "label": "pass"} for r in rows], "unexpected keys ['label']"),
])
def test_freeze_refuses_bad_labels(root, capsys, mutate, needle):
    p = root / "data" / "labels.jsonl"
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]
    p.write_text("\n".join(json.dumps(r) for r in mutate(rows)) + "\n", encoding="utf-8")
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert needle in capsys.readouterr().err
    assert not (root / "FROZEN.json").exists()


def test_freeze_refuses_missing_labels_file(root, capsys):
    (root / "data" / "labels.jsonl").unlink()
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "missing file" in capsys.readouterr().err


def test_freeze_refuses_unfilled_labeling_stub(root, capsys):
    (root / "LABELING.md").write_text(
        f"## task_completed\nDefinition: {probe.LABELING_PLACEHOLDER}\n\n"
        f"## grounded\nDefinition: {probe.LABELING_PLACEHOLDER}\n", encoding="utf-8")
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert probe.LABELING_PLACEHOLDER in capsys.readouterr().err


def test_freeze_refuses_missing_labeling(root, capsys):
    (root / "LABELING.md").unlink()
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "LABELING.md" in capsys.readouterr().err


def test_freeze_refuses_when_calls_exist(root, capsys):
    (root / "results").mkdir()
    (root / "results" / "calls.jsonl").write_text("", encoding="utf-8")
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "judge calls have already been made" in capsys.readouterr().err


def test_freeze_refuses_paraphrase_with_different_inputs(root, capsys):
    p = root / "prompts" / "groundedness.para2.txt"
    p.write_text(p.read_text(encoding="utf-8").replace("{{RETRIEVED_CONTEXT}}", "(none)"), encoding="utf-8")
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "differ from canonical" in capsys.readouterr().err


@pytest.mark.parametrize("rel", ["data/labels.jsonl", "data/turns.jsonl", "thresholds.yaml",
                                 "config.yaml", "LABELING.md", "prompts/task_completion.para1.txt"])
def test_run_refuses_after_any_hash_change(root, judge, capsys, rel):
    assert cli(root, "freeze") == 0
    p = root / rel
    p.write_text(p.read_text(encoding="utf-8") + "\n# edited after freeze\n", encoding="utf-8")
    assert cli(root, "run", transport=judge.transport()) == probe.EXIT_REFUSED
    err = capsys.readouterr().err
    assert f"{rel}: changed since freeze" in err
    assert judge.calls == 0


def test_crlf_checkout_does_not_break_freeze(root, judge):
    assert cli(root, "freeze") == 0
    p = root / "data" / "labels.jsonl"
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    probe.verify_frozen(probe.Paths(root))  # no raise


def test_unset_shipping_temperature_aborts(root, judge, capsys):
    write_config(root, fake_config(shipping_temperature=None))
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "shipping_temperature is unset" in capsys.readouterr().err
    with pytest.raises(probe.ProbeError, match="shipping_temperature is unset"):
        probe.validate_config(fake_config(shipping_temperature=None))
    # check does not need it (and never sends one); nor agent_model
    assert probe.validate_config(fake_config(shipping_temperature=None, agent_model=None), for_check=True) == []
    with pytest.raises(probe.ProbeError, match="agent_model must be set"):
        probe.validate_config(fake_config(agent_model=None))


def test_same_model_warning(root, capsys):
    write_config(root, fake_config(agent_model="fake-local-model"))
    assert cli(root, "freeze") == 0
    err = capsys.readouterr().err
    assert "SELF-PREFERENCE RISK" in err and "'local'" in err
    assert "'api'" not in err.split("SELF-PREFERENCE")[1]


def test_no_warning_when_models_differ():
    assert probe.validate_config(fake_config()) == []


# ---------------------------------------------------------------- run: resume + failures


def test_resume_skips_completed_and_never_duplicates(root, capsys):
    judge = FakeJudge()
    judge.fail_after = 57
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == probe.EXIT_INTERRUPTED
    first = completed(root)
    assert len(first) == 57
    assert [r["status"] for r in calls(root)].count("http_error") == 1
    # report refuses on a partial run
    assert cli(root, "report") == probe.EXIT_REFUSED
    assert "run is not complete" in capsys.readouterr().err

    judge.fail_after = None
    ok_before = judge.ok_calls
    assert cli(root, "run", transport=judge.transport()) == 0
    total = n_planned(root)
    assert judge.ok_calls - ok_before == total - 57  # only the remaining calls were made
    keys = [r["key"] for r in completed(root)]
    assert len(keys) == total and len(set(keys)) == total
    assert {r["key"] for r in first} <= set(keys)

    # a third run makes no calls at all
    ok_before = judge.ok_calls
    assert cli(root, "run", transport=judge.transport()) == 0
    assert judge.ok_calls == ok_before


def test_http_429_is_retried_then_interrupts(root):
    judge = FakeJudge()
    judge.fail_after = 0
    judge.fail_status = 429
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == probe.EXIT_INTERRUPTED
    assert judge.calls == probe.HTTP_RETRIES + 1
    (rec,) = calls(root)
    assert rec["status"] == "http_error" and "gave up" in rec["error"]


def test_non_retryable_http_error_stops_immediately(root):
    judge = FakeJudge()
    judge.fail_after = 0
    judge.fail_status = 401
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == probe.EXIT_INTERRUPTED
    assert judge.calls == 1
    assert "not retryable" in calls(root)[0]["error"]


def test_torn_last_line_is_redone_not_fatal(root, judge):
    judge.fail_after = 10
    assert cli(root, "freeze") == 0
    cli(root, "run", transport=judge.transport())
    log = root / "results" / "calls.jsonl"
    log.write_bytes(log.read_bytes() + b'{"key": "local|FAKE-01|task_comp')  # simulated crash mid-write
    judge.fail_after = None
    assert cli(root, "run", transport=judge.transport()) == 0
    keys = [r["key"] for r in completed(root)]
    assert len(keys) == len(set(keys)) == n_planned(root)
    _recs, unreadable = probe.read_calls(probe.Paths(root))
    assert unreadable == 1  # the torn line is kept (append-only) and counted, not rewritten


def test_parse_failure_is_logged_as_data(root):
    judge = FakeJudge()
    judge.garbage_turns = {"FAKE-02"}  # always returns fenced JSON for this turn
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    fails = [r for r in completed(root) if r["status"] == "parse_failure"]
    per_judge_turn = 2 * (10 + 3 * 4)  # 2 scorers x 22 calls
    assert len(fails) == 2 * per_judge_turn  # both judges
    assert all(r["turn_id"] == "FAKE-02" and r["score"] is None for r in fails)
    assert all(len(r["attempts"]) == 2 and "invalid JSON" in r["attempts"][1]["parse_error"] for r in fails)

    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    tc = rep["judges"]["local"]["scorers"]["task_completion"]
    assert tc["parse_failures"] == 22 and tc["calls"] == 88
    assert rep["judges"]["local"]["parse_failure_rate"] == pytest.approx(0.25)
    assert rep["judges"]["local"]["verdict"] == "INVALID"  # 0.25 > 0.10 pre-registered
    assert "FAKE-02" in tc["turns_excluded_from_sigma_A"]


def test_parse_retry_recovers(root):
    judge = FakeJudge()
    judge.garbage_turns = {"FAKE-03"}
    judge.garbage_times = 1  # first call for FAKE-03 is garbage, the retry is valid
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    retried = [r for r in completed(root) if len(r["attempts"]) == 2]
    assert len(retried) == 1 and retried[0]["status"] == "ok"
    assert retried[0]["attempts"][0]["parse_error"] and retried[0]["attempts"][1]["parse_error"] is None


def test_api_key_is_sent_from_env_and_never_logged(root, judge):
    assert cli(root, "freeze") == 0
    assert cli(root, "run", "--judge", "api", transport=judge.transport()) == 0
    assert set(judge.auth_headers) == {"Bearer fake-secret-value"}
    assert "fake-secret-value" not in (root / "results" / "calls.jsonl").read_text(encoding="utf-8")


def test_missing_api_key_env_refuses(root, judge, monkeypatch, capsys):
    monkeypatch.delenv(FAKE_KEY_ENV)
    assert cli(root, "freeze") == 0
    assert cli(root, "run", "--judge", "api", transport=judge.transport()) == probe.EXIT_REFUSED
    assert f"env var {FAKE_KEY_ENV} is not set" in capsys.readouterr().err


# ---------------------------------------------------------------- check


def test_check_prints_observed_facts_only(root, capsys):
    write_config(root, fake_config(shipping_temperature=None))  # check must not need it
    judge = FakeJudge()
    judge.extra_headers = {"x-ratelimit-remaining-requests": "99"}
    assert cli(root, "check", transport=judge.transport()) == 0
    out = capsys.readouterr().out
    assert "x-ratelimit-remaining-requests" in out and "99" in out
    rows = [json.loads(line) for line in (root / "results" / "check.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["judge"] for r in rows] == ["local", "api"]
    assert all(r["http_status"] == 200 and r["latency_s"] >= 0 for r in rows)
    # check logs are not judge calls on turns: freeze is still allowed afterwards
    write_config(root, fake_config())
    assert cli(root, "freeze") == 0


def test_check_reports_absent_rate_limit_headers(root, judge, capsys):
    assert cli(root, "check", transport=judge.transport()) == 0
    assert "none returned" in capsys.readouterr().out


# ---------------------------------------------------------------- end to end (real HTTP)


def _no_nan(s):
    raise ValueError(f"report.json contains {s}")


def test_dry_run_end_to_end_over_real_http(root):
    """freeze -> run -> report against a FAKE judge on a real localhost socket."""
    judge = FakeJudge(noise=0.05)
    server, base_url = serve(judge)
    try:
        cfg = fake_config()
        for j in cfg["judges"]:
            j["base_url"] = base_url
        write_config(root, cfg)
        assert cli(root, "freeze") == 0
        th_sha = probe.file_sha256(root / "thresholds.yaml")
        assert cli(root, "run") == 0
        assert cli(root, "report") == 0
    finally:
        server.shutdown()

    assert probe.file_sha256(root / "thresholds.yaml") == th_sha  # report never touches thresholds
    md = (root / "results" / "report.md").read_text(encoding="utf-8")
    for needle in ("2 of 4 Ledger scorers", "early signal, not validation", "G1 verdict (pre-registered)",
                   "| local |", "| api |", "Cohen's κ", "Spearman ρ", "UNVERIFIED", "FAKE-test-fixture=4", "None of this is production traffic"):
        assert needle in md, needle
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"), parse_constant=_no_nan)
    for name in ("local", "api"):
        j = rep["judges"][name]
        assert j["verdict"] == "PASS"  # noise +/-0.05 -> sigma well under 0.10
        assert j["scorers"]["task_completion"]["sigma_A"]["n"] == 4
        assert j["cost"]["http_attempts"] == 176
    assert rep["judges"]["api"]["cost"]["usd"] == pytest.approx(176 * (100 * 1.0 + 20 * 2.0) / 1e6)
    assert rep["judges"]["local"]["cost"]["usd"] is None
    assert rep["all_judges_fire"] is False
    # FAKE-01/03 high, FAKE-02/04 low; labels: TC pass,pass,pass,fail -> FAKE-02 disagrees
    assert rep["judges"]["local"]["scorers"]["task_completion"]["agreement"]["accuracy"]["value"] == pytest.approx(0.75)
    assert rep["judges"]["local"]["scorers"]["groundedness"]["agreement"]["accuracy"]["value"] == pytest.approx(1.0)


@pytest.mark.parametrize("labeller,disclosed", [("owner", False), ("Owner", False), ("claude-opus-5.5", True)])
def test_report_discloses_non_owner_labels(root, judge, labeller, disclosed):
    write_config(root, fake_config(labeller=labeller))
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    md = (root / "results" / "report.md").read_text(encoding="utf-8")
    assert ("not the owner" in md) == disclosed
    assert f"One labeller ({labeller})" in md
    assert json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))["labeller"] == labeller


@pytest.mark.parametrize("bad", [None, "", "  "])
def test_labeller_required(bad):
    with pytest.raises(probe.ProbeError, match="labeller must be set"):
        probe.validate_config(fake_config(labeller=bad))


def test_report_says_switch_when_every_judge_fires(root):
    judge = FakeJudge(noise=1.0)  # scores bounce across the whole range
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    assert {j["sigma_band"] for j in rep["judges"].values()} == {"FIRE"}
    assert probe.ALL_JUDGES_FIRE_TEXT in (root / "results" / "report.md").read_text(encoding="utf-8")


def test_verdict_flip_rate(root):
    judge = FakeJudge(noise=0.0)
    judge.noise_by_host = {"fake-api": 0.3}  # FAKE-02 (0.3) and FAKE-04 (0.1) can cross 0.5
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    local = rep["judges"]["local"]["scorers"]["task_completion"]
    assert local["verdict_flip_rate_A"] == 0.0
    assert local["sigma_A"]["mean"] == pytest.approx(0.0, abs=1e-12)  # np.std of identical floats ~1e-17
    assert rep["judges"]["api"]["scorers"]["task_completion"]["verdict_flip_rate_A"] > 0


# ---------------------------------------------------------------- per-judge turn subsets


def _split_sources(root):
    """FAKE-01/02 become 'synthetic', FAKE-03/04 'owner-usage'."""
    p = root / "data" / "turns.jsonl"
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
    for r in rows:
        r["source"] = "synthetic" if r["id"] in ("FAKE-01", "FAKE-02") else "owner-usage"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _subset_config():
    cfg = fake_config()
    cfg["judges"][1]["sources"] = ["synthetic"]  # the api judge sees only synthetic turns
    return cfg


def test_judge_sees_only_its_sources(root, judge):
    _split_sources(root)
    write_config(root, _subset_config())
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    rows = completed(root)
    assert {r["turn_id"] for r in rows if r["judge"] == "local"} == {"FAKE-01", "FAKE-02", "FAKE-03", "FAKE-04"}
    assert {r["turn_id"] for r in rows if r["judge"] == "api"} == {"FAKE-01", "FAKE-02"}
    assert len(rows) == (4 + 2) * 2 * 22
    # the api judge was never sent an owner-usage turn
    api_prompts = [b["messages"][0]["content"] for b in judge.bodies if b["model"] == "fake-api-model"]
    assert api_prompts and not any("FAKE-03" in t or "FAKE-04" in t for t in api_prompts)


def test_report_states_turn_sets_and_common_subset(root, judge):
    _split_sources(root)
    write_config(root, _subset_config())
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    assert rep["judges"]["local"]["n_turns"] == 4 and rep["judges"]["api"]["n_turns"] == 2
    assert rep["judges"]["api"]["sources"] == ["synthetic"] and rep["judges"]["local"]["sources"] is None
    assert rep["judges_saw_same_turns"] is False
    cs = rep["common_subset"]
    assert cs["turn_ids"] == ["FAKE-01", "FAKE-02"] and set(cs["judges"]) == {"local", "api"}
    for name in ("local", "api"):
        assert set(cs["judges"][name]["scorer_verdicts"]) == set(probe.SCORERS)
    md = (root / "results" / "report.md").read_text(encoding="utf-8")
    for needle in ("## Turns each judge saw", "| api | synthetic | 2 |", "| local | all turns | 4 |",
                   "The judges saw different turn sets", "## Common-subset comparison (2 turns seen by every judge)",
                   "### Per-scorer verdicts", "judge (worst-of)"):
        assert needle in md, needle


def test_freeze_refuses_judge_with_no_matching_turns(root, capsys):
    cfg = fake_config()
    cfg["judges"][1]["sources"] = ["nonexistent-source"]
    write_config(root, cfg)
    assert cli(root, "freeze") == probe.EXIT_REFUSED
    assert "no turns match" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [[], "synthetic", [""], [1]])
def test_sources_validated(bad):
    cfg = fake_config()
    cfg["judges"][0]["sources"] = bad
    with pytest.raises(probe.ProbeError, match="sources must be"):
        probe.validate_config(cfg)


# ---------------------------------------------------------------- verdicts never use agreement


def test_per_scorer_verdicts_and_judge_worst_of():
    def per(tc_a, tc_b, gr_a, gr_b, pf=0):
        return {"task_completion": {"sigma_A": {"mean": tc_a}, "sigma_B_pooled": {"mean": tc_b},
                                    "parse_failure_rate": 0.0, "parse_failures": 0},
                "groundedness": {"sigma_A": {"mean": gr_a}, "sigma_B_pooled": {"mean": gr_b},
                                 "parse_failure_rate": pf / 50, "parse_failures": pf}}
    l1 = {"target_sigma": 0.10, "kill_sigma": 0.25, "max_parse_failure_rate": 0.10}
    v = probe.verdicts(per(0.05, 0.08, 0.12, 0.30), 100, l1)
    assert v["scorer_verdicts"]["task_completion"]["verdict"] == "PASS"
    assert v["scorer_verdicts"]["groundedness"]["verdict"] == "FIRE"
    assert v["verdict"] == "FIRE"  # judge level = worst of both scorers
    v = probe.verdicts(per(0.05, 0.08, 0.05, 0.06, pf=20), 100, l1)
    assert v["scorer_verdicts"]["groundedness"]["verdict"] == "INVALID"  # 20/50 > 0.10
    assert v["scorer_verdicts"]["task_completion"]["verdict"] == "PASS"


def test_agreement_never_changes_a_verdict(tmp_path, monkeypatch):
    """Same judge scores, opposite labels: agreement flips, every verdict stays identical."""
    import shutil as _sh
    from conftest import FIXTURES, PROBE, FAKE_LABELING
    import yaml as _yaml
    reports = []
    for flip in (False, True):
        r = tmp_path / f"probe_{flip}"
        _sh.copytree(PROBE / "prompts", r / "prompts")
        th = _yaml.safe_load((PROBE / "thresholds.yaml").read_text(encoding="utf-8"))
        th["agreement"]["bootstrap_resamples"] = 50
        (r / "thresholds.yaml").write_text(_yaml.safe_dump(th), encoding="utf-8")
        (r / "data").mkdir()
        _sh.copy(FIXTURES / "FAKE_turns.jsonl", r / "data" / "turns.jsonl")
        rows = [json.loads(x) for x in (FIXTURES / "FAKE_labels.jsonl").read_text(encoding="utf-8").splitlines()]
        if flip:
            rows = [{**x, "task_completed": not x["task_completed"], "grounded": not x["grounded"]} for x in rows]
        (r / "data" / "labels.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
        (r / "LABELING.md").write_text(FAKE_LABELING, encoding="utf-8")
        write_config(r, fake_config())
        monkeypatch.setenv(FAKE_KEY_ENV, "k")
        monkeypatch.setattr(probe, "_sleep", lambda s: None)
        judge = FakeJudge(noise=0.2)  # fresh judge each time: identical score sequence
        assert cli(r, "freeze") == 0 and cli(r, "run", transport=judge.transport()) == 0
        assert cli(r, "report") == 0
        reports.append(json.loads((r / "results" / "report.json").read_text(encoding="utf-8")))
    a, b = reports
    for name in ("local", "api"):
        ja, jb = a["judges"][name], b["judges"][name]
        assert ja["verdict"] == jb["verdict"] and ja["scorer_verdicts"] == jb["scorer_verdicts"]
        acc = [j["scorers"]["task_completion"]["agreement"]["accuracy"]["value"] for j in (ja, jb)]
        assert acc[0] != acc[1]  # agreement did change


def test_counts_match_design(root):
    cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    turns = probe.read_jsonl(root / "data" / "turns.jsonl")
    keys = list(probe.plan_keys(turns, cfg, ["local"]))
    c = Counter((k[3], k[4]) for k in keys)
    assert c[("A", "canonical")] == 4 * 2 * 10
    assert all(c[("B", p)] == 4 * 2 * 4 for p in probe.PARAPHRASES)
    assert len(keys) == len(set(keys)) == 4 * 2 * 22


# ---------------------------------------------------------------- A: per-scorer label fields


def test_agreement_uses_each_scorers_own_label_field(root, judge):
    # Fixture: task_completed = T,T,T,F; grounded = T,F,T,F. Judge base scores: high, low, high, low.
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    tc = rep["judges"]["local"]["scorers"]["task_completion"]["agreement"]
    gr = rep["judges"]["local"]["scorers"]["groundedness"]["agreement"]
    assert (tc["label_field"], tc["labels_true"], tc["accuracy"]["value"]) == ("task_completed", 3, 0.75)
    assert (gr["label_field"], gr["labels_true"], gr["accuracy"]["value"]) == ("grounded", 2, 1.0)
    md = (root / "results" / "report.md").read_text(encoding="utf-8")
    assert "task_completion vs `task_completed`, groundedness vs `grounded`" in md


# ---------------------------------------------------------------- B: constrained decoding


def _judge_cfg(**over):
    cfg = fake_config()
    cfg["judges"][0].update(over)
    return cfg


@pytest.mark.parametrize("over,needle", [
    ({"constrained_decoding": "yes"}, "constrained_decoding must be one of"),
    ({"constrained_decoding": None}, "constrained_decoding must be one of"),
    ({"extra_body": {"response_format": {"type": "json_object"}}}, "but constrained_decoding is 'none'"),
    ({"constrained_decoding": "json_schema", "extra_body": {"response_format": {"type": "json_object"}}},
     "response_format.type is 'json_object' but constrained_decoding is 'json_schema'"),
    ({"constrained_decoding": "json_object"}, "extra_body is empty"),
])
def test_constrained_decoding_declaration_must_match_body(over, needle):
    with pytest.raises(probe.ProbeError, match=re.escape(needle)):
        probe.validate_config(_judge_cfg(**over))


def test_constrained_decoding_recorded_on_every_row_and_in_report(root, judge):
    rf = {"type": "json_object"}
    write_config(root, _judge_cfg(constrained_decoding="json_object", extra_body={"response_format": rf}))
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    rows = completed(root)
    assert {r["constrained_decoding"] for r in rows if r["judge"] == "local"} == {"json_object"}
    assert {r["constrained_decoding"] for r in rows if r["judge"] == "api"} == {"none"}
    local_bodies = [b for b in judge.bodies if b["model"] == "fake-local-model"]
    assert local_bodies and all(b["response_format"] == rf for b in local_bodies)
    assert all("response_format" not in b for b in judge.bodies if b["model"] == "fake-api-model")
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    assert rep["judges"]["local"]["constrained_decoding"] == ["json_object"]
    assert rep["judges"]["api"]["constrained_decoding"] == ["none"]
    assert "| local | `fake-local-model` | 4 | json_object |" in (root / "results" / "report.md").read_text(encoding="utf-8")


def test_check_probes_whether_constraint_is_honoured(root, capsys):
    write_config(root, _judge_cfg(constrained_decoding="json_object",
                                  extra_body={"response_format": {"type": "json_object"}}))
    judge = FakeJudge()
    assert cli(root, "check", transport=judge.transport()) == 0
    assert "constraint:         honored" in capsys.readouterr().out

    judge.honor_constraints = False  # server ignores the parameter
    assert cli(root, "check", transport=judge.transport()) == probe.EXIT_REFUSED
    captured = capsys.readouterr()
    assert "NOT HONORED" in captured.out and "NOT HONORED" in captured.err
    row = [json.loads(x) for x in (root / "results" / "check.jsonl").read_text(encoding="utf-8").splitlines()][-2]
    assert row["judge"] == "local" and row["constraint_probe"]["verdict"].startswith("NOT HONORED")


def test_check_says_could_not_test_when_probe_request_fails(root, capsys):
    cfg = _judge_cfg(constrained_decoding="json_object", extra_body={"response_format": {"type": "json_object"}})
    cfg["judges"] = cfg["judges"][:1]
    write_config(root, cfg)
    judge = FakeJudge()
    judge.fail_after = 1  # the ping succeeds; the constraint probe gets HTTP 503
    assert cli(root, "check", transport=judge.transport()) == probe.EXIT_REFUSED
    out = capsys.readouterr().out
    assert "COULD NOT TEST" in out and "NOT HONORED" not in out


def test_check_skips_constraint_probe_when_none(root, judge, capsys):
    assert cli(root, "check", transport=judge.transport()) == 0
    assert "constraint probe" not in capsys.readouterr().out
    assert judge.calls == 2  # one ping per judge, nothing else


# ---------------------------------------------------------------- C: finish_reason


def test_finish_reason_logged_and_truncation_flagged(root, capsys):
    judge = FakeJudge()
    judge.finish_reason = "length"
    assert cli(root, "check", transport=judge.transport()) == 0
    captured = capsys.readouterr()
    assert "finish_reason:      length" in captured.out
    assert "TRUNCATED: finish_reason=length" in captured.err

    assert cli(root, "freeze") == 0
    assert cli(root, "run", "--judge", "local", transport=judge.transport()) == 0
    assert "finish_reason=length" in capsys.readouterr().err
    assert all(a["finish_reason"] == "length" for r in completed(root) for a in r["attempts"])


def test_finish_reason_counts_in_report(root, judge):
    assert cli(root, "freeze") == 0
    assert cli(root, "run", transport=judge.transport()) == 0
    assert cli(root, "report") == 0
    rep = json.loads((root / "results" / "report.json").read_text(encoding="utf-8"))
    assert rep["judges"]["local"]["cost"]["finish_reasons"] == {"stop": 176}
    assert rep["judges"]["local"]["cost"]["truncated_attempts"] == 0
    assert "finish_reason counts" in (root / "results" / "report.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- D: VRAM in check


@pytest.mark.parametrize("before,after,size,spill", [
    (700, 2700, 4000, True),    # rose 2000 MiB for a 4000 MiB model -> likely partly on CPU
    (700, 5100, 4000, False),   # rose 4400 MiB (weights + KV cache) -> fully on GPU
    (700, 5100, None, False),   # size unknown -> no spill verdict, says so
])
def test_check_reports_vram_and_spill(root, judge, capsys, monkeypatch, before, after, size, spill):
    readings = iter([before, after])
    monkeypatch.setattr(probe, "gpu_used_mib", lambda: next(readings))
    monkeypatch.setattr(probe, "gpu_total_mib", lambda: 6141)
    cfg = _judge_cfg(vram_probe=True, model_size_mib=size)
    cfg["judges"] = cfg["judges"][:1]
    write_config(root, cfg)
    assert cli(root, "check", transport=judge.transport()) == 0
    captured = capsys.readouterr()
    assert f"before {before} MiB -> after {after} MiB (delta {after - before}, total 6141" in captured.out
    assert ("POSSIBLE SPILL TO SYSTEM RAM" in captured.err) == spill
    if size is None:
        assert "spill check skipped" in captured.err
    row = json.loads((root / "results" / "check.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["vram"]["delta_mib"] == after - before


def test_judge_cost_flags_prompts_that_may_not_fit_context():
    def rec(pt):
        return {"ts_utc": "2026-09-29T00:00:00Z", "attempts": [{"usage": {"prompt_tokens": pt, "completion_tokens": 10}}]}
    c = probe.judge_cost([rec(3000), rec(7300), rec(7000)], {"context_window": 8192}, 1024)
    # 7300 + 1024 > 8192 flagged; 7000 + 1024 = 8024 fits
    assert (c["max_prompt_tokens"], c["attempts_over_context"]) == (7300, 1)
    assert probe.judge_cost([rec(9000)], {"context_window": None}, 1024)["attempts_over_context"] is None


@pytest.mark.parametrize("bad", [0, -5, 8.5, True, "8192"])
def test_context_window_validated(bad):
    cfg = fake_config()
    cfg["judges"][0]["context_window"] = bad
    with pytest.raises(probe.ProbeError, match="context_window"):
        probe.validate_config(cfg)


def test_assess_vram_distinguishes_failed_call_from_missing_nvidia_smi():
    assert "call failed" in probe.assess_vram(700, None, 6141, 4000)["warnings"][0]
    assert "nvidia-smi" in probe.assess_vram(None, None, None, 4000)["warnings"][0]


def test_check_vram_unmeasured_without_nvidia_smi(root, judge, capsys, monkeypatch):
    monkeypatch.setattr(probe, "gpu_used_mib", lambda: None)
    monkeypatch.setattr(probe, "gpu_total_mib", lambda: None)
    write_config(root, _judge_cfg(vram_probe=True, model_size_mib=4000))
    assert cli(root, "check", transport=judge.transport()) == 0
    assert "VRAM not measured" in capsys.readouterr().err
