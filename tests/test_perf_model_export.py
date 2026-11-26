"""The `/api/show` export pin ignores the order of the parameter lines, and nothing else.

Run 9 (2026-11-22): after a reboot Ollama 0.40.16 returned the same seven parameter lines in a new
order, so every post-reboot L8 session refused `model_export_changed` on an unchanged model. First
in the `parameters` field (PR #28), then in the `PARAMETER` lines of `modelfile` (L8 session 1
attempt L8-session1-20261122T110725541774Z, fixtures in `fixtures/perf/run9-show-20261122/`).
"""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ledger import perf_protocol
from ledger.perf_evidence import document_sha256, model_export_sha256_of
from ledger.perf_fake import FAKE_SHOW, fake_contract

SHOWS = Path(__file__).parent / "fixtures" / "perf" / "run9-show-20261122"
PINNED, SERVED = SHOWS / "show-v2.json", SHOWS / "show-now-20261122.json"

# The two orders observed on the owner machine (pinned before the reboot, served after it).
BEFORE = [
    "top_p                          0.8",
    "num_ctx                        8192",
    "repeat_penalty                 1",
    'stop                           "<|im_start|>"',
    'stop                           "<|im_end|>"',
    "temperature                    0.7",
    "top_k                          20",
]
AFTER = BEFORE[1:] + BEFORE[:1]


def show(lines, **extra):
    return {
        "modelfile": "FROM qwen3:4b-instruct-2507-q4_K_M\n",
        "parameters": "\n".join(lines),
        "template": "{{ .Prompt }}",
        "details": {"format": "gguf", "family": "qwen3"},
        "modified_at": "2026-11-11T17:57:04.081465236+05:30",
        **extra,
    }


def test_the_observed_reboot_reorder_keeps_the_pin():
    assert document_sha256(show(BEFORE)) != document_sha256(show(AFTER))  # the Run 9 failure
    assert model_export_sha256_of(show(BEFORE)) == model_export_sha256_of(show(AFTER))


@pytest.mark.parametrize(
    "changed",
    [
        [line.replace("0.7", "0.6") for line in BEFORE],  # a changed value
        BEFORE[:-1],  # a dropped line
        BEFORE + ['stop                           "<|im_end|>"'],  # a duplicated line counts
        BEFORE + ["min_p                          0"],  # an added parameter
    ],
)
def test_any_change_to_the_parameter_lines_still_breaks_the_pin(changed):
    assert model_export_sha256_of(show(changed)) != model_export_sha256_of(show(BEFORE))


@pytest.mark.parametrize(
    "field, value",
    [("modelfile", "FROM qwen3:8b\n"), ("template", "{{ .System }}"), ("details", {"format": "gguf"})],
)
def test_every_other_field_is_hashed_exactly_as_returned(field, value):
    assert model_export_sha256_of(show(BEFORE, **{field: value})) != model_export_sha256_of(show(BEFORE))


def test_a_show_without_text_parameters_hashes_like_the_plain_document():
    for document in ({"modelfile": "x", "template": "y"}, {"parameters": None}, ["not", "an", "object"]):
        assert model_export_sha256_of(document) == document_sha256(document)


def test_the_run_check_and_capture_pins_hash_the_same_way(monkeypatch):
    # capture-pins pins the pre-reboot order; the run reads the post-reboot order and must agree.
    pinned = model_export_sha256_of(show(BEFORE))
    env = SimpleNamespace(
        contract=SimpleNamespace(model="ledger-judge-qwen3-4b-8k", guards=SimpleNamespace(max_host_gap_s=3.0))
    )
    monkeypatch.setattr(perf_protocol, "_post", lambda *args, **kwargs: show(AFTER))
    assert perf_protocol.model_export_sha256(env) == pinned


# --- `modelfile` PARAMETER lines (L8 session 1 attempt L8-session1-20261122T110725541774Z) ---


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def pr28_hash(show):
    """The PR #28 hash (only `parameters` sorted), which produced the v2 pin."""
    return document_sha256({**show, "parameters": "\n".join(sorted(show["parameters"].split("\n")))})


def with_modelfile(show, edit):
    lines = show["modelfile"].split("\n")
    edit(lines)
    return {**show, "modelfile": "\n".join(lines)}


def test_the_fixtures_are_the_recorded_exports():
    assert hashlib.sha256(PINNED.read_bytes()).hexdigest() == (
        "09f5f8b8e6f8f70bc64948b9844be0f938e654d3f039fea5cd1fccf309c65458"
    )
    assert hashlib.sha256(SERVED.read_bytes()).hexdigest() == (
        "c9e9665df066efc79c48100c01d40aa9c1c23462023eebd995850522b6c55aba"
    )
    pinned, served = load(PINNED), load(SERVED)
    assert [k for k in pinned if pinned[k] != served.get(k)] == ["modelfile"]
    assert set(pinned) == set(served)
    assert sorted(pinned["modelfile"].split("\n")) == sorted(served["modelfile"].split("\n"))
    # The v2 pin and the hash the refused attempt observed.
    assert pr28_hash(pinned).startswith("323b2fce")
    assert pr28_hash(served).startswith("d75b8814")


def test_the_observed_modelfile_reorder_keeps_the_pin():
    assert model_export_sha256_of(load(PINNED)) == model_export_sha256_of(load(SERVED))


def test_the_run_check_accepts_the_served_export_against_a_pin_of_the_pinned_one(monkeypatch):
    pinned = model_export_sha256_of(load(PINNED))
    env = SimpleNamespace(
        contract=SimpleNamespace(model="ledger-judge-qwen3-4b-8k", guards=SimpleNamespace(max_host_gap_s=3.0))
    )
    monkeypatch.setattr(perf_protocol, "_post", lambda *args, **kwargs: load(SERVED))
    assert perf_protocol.model_export_sha256(env) == pinned


def _replace(old, new):
    def edit(lines):
        lines[lines.index(old)] = new

    return edit


@pytest.mark.parametrize(
    "edit",
    [
        _replace("PARAMETER top_k 20", "PARAMETER top_k 21"),  # a changed value
        _replace("PARAMETER temperature 0.7", "PARAMETER temperature 0.70"),  # same number, new text
        lambda lines: lines.remove("PARAMETER top_p 0.8"),  # a removed line
        lambda lines: lines.insert(lines.index("PARAMETER top_k 20"), "PARAMETER min_p 0"),  # added
        lambda lines: lines.insert(lines.index("PARAMETER top_k 20"), "PARAMETER stop <|im_end|>"),  # dup
    ],
    ids=["value", "text", "removed", "added", "duplicated"],
)
def test_any_change_to_a_modelfile_parameter_line_breaks_the_pin(edit):
    for path in (PINNED, SERVED):
        show = load(path)
        assert model_export_sha256_of(with_modelfile(show, edit)) != model_export_sha256_of(show)


FROM_LINE = next(line for line in load(PINNED)["modelfile"].split("\n") if line.startswith("FROM /"))


def _swap(a, b):
    def edit(lines):
        i, j = lines.index(a), lines.index(b)
        lines[i], lines[j] = lines[j], lines[i]

    return edit


@pytest.mark.parametrize(
    "edit",
    [
        _swap("<tools>", "</tools>"),  # two lines inside TEMPLATE
        _swap("   1. Definitions.", "   END OF TERMS AND CONDITIONS"),  # two lines inside LICENSE
        _swap("PARAMETER top_k 20", '{{- end }}"""'),  # a PARAMETER line and the TEMPLATE close
        lambda lines: lines.insert(lines.index("PARAMETER top_k 20") + 1, ""),  # a line inside the run
        _replace("<tools>", "<tool>"),  # TEMPLATE content
        _replace(FROM_LINE, FROM_LINE[:-1] + "0"),  # the FROM line (blob digest)
    ],
    ids=["template-order", "license-order", "parameter-across-template", "split-run", "template", "from"],
)
def test_every_non_parameter_line_keeps_its_content_and_position(edit):
    show = load(PINNED)
    assert model_export_sha256_of(with_modelfile(show, edit)) != model_export_sha256_of(show)


def test_parameter_lines_do_not_cross_a_non_parameter_line():
    base = "FROM m\nPARAMETER a 1\nPARAMETER b 2\nSYSTEM s\nPARAMETER c 3\n"
    moved = "FROM m\nPARAMETER a 1\nSYSTEM s\nPARAMETER b 2\nPARAMETER c 3\n"
    reordered = "FROM m\nPARAMETER b 2\nPARAMETER a 1\nSYSTEM s\nPARAMETER c 3\n"
    assert model_export_sha256_of({"modelfile": moved}) != model_export_sha256_of({"modelfile": base})
    assert model_export_sha256_of({"modelfile": reordered}) == model_export_sha256_of({"modelfile": base})


def test_parameter_text_inside_a_quoted_block_is_not_sorted():
    base = 'FROM m\nTEMPLATE """\nPARAMETER b 2\nPARAMETER a 1\n"""\nPARAMETER a 1\n'
    swapped = 'FROM m\nTEMPLATE """\nPARAMETER a 1\nPARAMETER b 2\n"""\nPARAMETER a 1\n'
    assert model_export_sha256_of({"modelfile": swapped}) != model_export_sha256_of({"modelfile": base})
    one_line = 'FROM m\nSYSTEM """x"""\nPARAMETER b 2\nPARAMETER a 1\n'  # opens and closes: top-level after
    assert model_export_sha256_of({"modelfile": one_line}) == model_export_sha256_of(
        {"modelfile": 'FROM m\nSYSTEM """x"""\nPARAMETER a 1\nPARAMETER b 2\n'}
    )


def test_the_fake_export_hash_is_unchanged():
    # FAKE_SHOW has no PARAMETER lines: the FAKE contract and every rehearsal pin keep their value.
    assert model_export_sha256_of(FAKE_SHOW) == document_sha256(FAKE_SHOW)
    assert fake_contract().model_export_sha256 == document_sha256(FAKE_SHOW)


def test_a_parameter_line_that_opens_a_quoted_block_is_never_sorted():
    # `PARAMETER stop """` opens a block; the PARAMETER-looking lines inside it keep their order.
    base = 'FROM m\nPARAMETER stop """\nPARAMETER b 2\nPARAMETER a 1\n"""\n'
    swapped = 'FROM m\nPARAMETER stop """\nPARAMETER a 1\nPARAMETER b 2\n"""\n'
    assert model_export_sha256_of({"modelfile": swapped}) != model_export_sha256_of({"modelfile": base})
