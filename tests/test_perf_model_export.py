"""The `/api/show` export pin ignores the order of the `parameters` lines, and nothing else.

Run 9 (2026-11-22): after a reboot Ollama 0.40.16 returned the same seven parameter lines in a new
order, so every post-reboot L8 session refused `model_export_changed` on an unchanged model.
"""

from types import SimpleNamespace

import pytest

from ledger import perf_protocol
from ledger.perf_evidence import document_sha256, model_export_sha256_of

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
