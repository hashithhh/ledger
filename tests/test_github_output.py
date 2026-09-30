"""GitHub output of the gate (vault 4.4: "failing case named in the check output").

`ledger run --github` adds, on top of the normal output and exit code:
- one `::error` annotation per failing case (title names the case; message carries its expected behaviour)
- a `::warning` per case the gate could not decide
- a Markdown table in $GITHUB_STEP_SUMMARY and `state=` / `run-id=` in $GITHUB_OUTPUT
Workflow-command values are escaped (% CR LF, and : , in properties) so case text cannot inject commands.
"""

from ledger import github

RUN = {
    "id": 12,
    "state": "regressed",
    "k": 3,
    "min_passes": 2,
    "summary": {"passed": 1, "failed": 1, "error": 1, "pending": 0},
    "cases": [
        {"case_id": 1, "scorer": "task_completion", "verdict": "pass", "threshold": 0.5,
         "expected_behaviour": "FAKE ok",
         "attempts": [{"value": 0.9, "status": "scored", "agent_error": None}]},
        {"case_id": 2, "scorer": "path_efficiency", "verdict": "fail", "threshold": 0.5,
         "expected_behaviour": "FAKE: one search\nthen answer 100%",
         "attempts": [{"value": 0.25, "status": "scored", "agent_error": None},
                      {"value": None, "status": "agent_error", "agent_error": "TimeoutError: FAKE"}]},
        {"case_id": 3, "scorer": "groundedness", "verdict": "error", "threshold": 0.5,
         "expected_behaviour": "FAKE", "reason": "FAKE: judge down", "attempts": []},
    ],
}  # fmt: skip


def test_escaping_follows_the_workflow_command_rules():
    assert github.escape_data("50%\r\nnext") == "50%25%0D%0Anext"
    assert github.escape_property("a:b,c%\n") == "a%3Ab%2Cc%25%0A"


def test_failing_cases_become_error_annotations_naming_the_case():
    lines = github.annotations(RUN)
    errors = [ln for ln in lines if ln.startswith("::error")]
    assert len(errors) == 1
    assert errors[0].startswith("::error title=Ledger regression%3A case #2 (path_efficiency)::")
    assert "expected: FAKE: one search%0Athen answer 100%25" in errors[0]
    assert "attempts: 0.25, agent error" in errors[0]


def test_undecided_cases_become_warnings():
    warnings = [ln for ln in github.annotations(RUN) if ln.startswith("::warning")]
    assert warnings == ["::warning title=Ledger could not decide case #3 (groundedness)::FAKE: judge down"]


def test_step_summary_is_a_markdown_table():
    md = github.summary_markdown(RUN)
    assert md.startswith("## Ledger gate: REGRESSED")
    assert "| #2 | path_efficiency | **FAIL** |" in md and "| #1 | task_completion | pass |" in md
    assert "1 passed, 1 failed, 1 error" in md
    assert "one search then answer 100%" in md  # newlines flattened inside the table cell


def test_write_outputs_appends_to_the_github_files(tmp_path, monkeypatch, capsys):
    summary, output = tmp_path / "summary.md", tmp_path / "output.txt"
    output.write_text("earlier=1\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    github.emit(RUN)
    assert "::error title=Ledger regression%3A case #2" in capsys.readouterr().out
    assert summary.read_text(encoding="utf-8").startswith("## Ledger gate: REGRESSED")
    assert output.read_text(encoding="utf-8") == "earlier=1\nstate=regressed\nrun-id=12\n"


def test_emit_without_github_env_only_prints(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    github.emit(RUN)
    assert "::error" in capsys.readouterr().out
