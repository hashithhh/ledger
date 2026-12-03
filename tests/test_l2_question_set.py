"""scripts/l2_question_set.py: validates and freezes the owner's P0.2 set. All text here is FAKE filler."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("l2qs", ROOT / "scripts" / "l2_question_set.py")
qs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qs)

from ledger import workload as wl  # noqa: E402


def _fake(n):
    return [f"FAKE filler {i} token{i} marker{i * 7}?" for i in range(n)]


def _write(tmp_path, lines, name="q.txt"):
    p = tmp_path / name
    p.write_text("# owner comment\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return p


def test_parse_skips_comments_and_blank_lines():
    assert qs.parse("# c\n\n a \n#x\nb\n") == ["a", "b"]


def test_build_writes_a_loadable_nexus_workload(tmp_path, capsys):
    out = tmp_path / "w.json"
    assert qs.main(["build", str(_write(tmp_path, _fake(220))), "--name", "p02", "--out", str(out)]) == 0
    w = wl.load_workload(out)
    assert (w.name, w.dataset, len(w.questions)) == ("p02", "nexus-scripted-workload", 220)
    assert w.questions[0] == {"id": "q0001", "question": _fake(1)[0]}
    assert json.loads(out.read_text())["provenance"]["written_by"] == "owner"
    assert json.loads(capsys.readouterr().out)["questions"] == 220


def test_build_is_byte_deterministic(tmp_path):
    src = _write(tmp_path, _fake(205))
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    qs.main(["build", str(src), "--name", "p02", "--out", str(a)])
    qs.main(["build", str(src), "--name", "p02", "--out", str(b)])
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize("lines,match", [
    (_fake(199), "at least 200"),
    (_fake(210) + [_fake(1)[0].upper() + "  "], "duplicates q0001"),
    (_fake(210) + ["short"], "length"),
])  # fmt: skip
def test_build_refuses_sets_that_cannot_count(tmp_path, capsys, lines, match):
    out = tmp_path / "w.json"
    assert qs.main(["build", str(_write(tmp_path, lines)), "--name", "p02", "--out", str(out)]) == 1
    assert match in capsys.readouterr().err and not out.exists()


def test_build_warns_below_margin_and_on_near_duplicates(tmp_path, capsys):
    near = [
        "FAKE alpha beta gamma delta epsilon zeta eta",
        "FAKE alpha beta gamma delta epsilon zeta theta eta",
    ]
    out = tmp_path / "w.json"
    assert (
        qs.main(["build", str(_write(tmp_path, _fake(201) + near)), "--name", "p02", "--out", str(out)]) == 0
    )
    err = capsys.readouterr().err
    assert "margin of 220" in err and "q0202 and q0203 are near-duplicates" in err


def test_build_will_not_overwrite_a_different_existing_set_without_force(tmp_path, capsys):
    out = tmp_path / "w.json"
    qs.main(["build", str(_write(tmp_path, _fake(200))), "--name", "p02", "--out", str(out)])
    other = _write(tmp_path, _fake(201), name="other.txt")
    assert qs.main(["build", str(other), "--name", "p02", "--out", str(out)]) == 1
    assert qs.main(["build", str(other), "--name", "p02", "--out", str(out), "--force"]) == 0


def _git(repo, *argv):
    return subprocess.run(["git", "-C", str(repo), *argv], check=True, capture_output=True, text=True).stdout


def test_verify_checks_the_file_against_its_freeze_commit(tmp_path, capsys, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@users.noreply.github.com")
    _git(repo, "config", "user.name", "t")
    out = repo / "workloads" / "p02.json"
    qs.main(["build", str(_write(tmp_path, _fake(220))), "--name", "p02", "--out", str(out)])
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "freeze")
    sha = _git(repo, "rev-parse", "HEAD").strip()
    monkeypatch.chdir(repo)
    capsys.readouterr()
    assert qs.main(["verify", str(out), "--commit", sha]) == 0
    assert json.loads(capsys.readouterr().out)["frozen"] is True
    out.write_bytes(out.read_bytes().replace(b"FAKE filler 3 ", b"FAKE filler 3 edited "))
    assert qs.main(["verify", str(out), "--commit", sha]) == 1
    assert "differs from the frozen copy" in capsys.readouterr().err


def test_verify_refuses_a_frozen_set_the_runner_cannot_load(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    out = repo / "fixture.json"
    data = qs.build_workload(_fake(200), "fixture", "0" * 64)
    data["questions"][1]["id"] = data["questions"][0]["id"]
    out.write_bytes(qs.dumps(data))
    _git(repo, "add", out.name)
    _git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@users.noreply.github.com",
        "commit",
        "-qm",
        "fixture",
    )
    monkeypatch.chdir(repo)
    assert qs.main(["verify", str(out), "--commit", "HEAD"]) == 1
    assert "duplicate question id" in capsys.readouterr().err
