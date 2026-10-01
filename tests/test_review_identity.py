"""REVIEW tests for identity.py (OWNER-REWRITE draft): property checks over many generated inputs.

Added 2026-10-01 (overnight run 3, chunk C). `hypothesis` is NOT installed (installing it needs network the
run does not have), so the properties run over a SEEDED random loop (seed 20261001, 3,000 cases).
A failing test is a FINDING against the current draft; the draft is not changed.
"""

import random
import re
import unicodedata

import pytest

from ledger.identity import turn_id

HEX64 = re.compile(r"^[0-9a-f]{64}$")
ALPHABET = "abcXYZ019._:-/ é漢字🙂\t\n'\"\\"


def _strings(rng: random.Random, n: int) -> list[str]:
    return ["".join(rng.choice(ALPHABET) for _ in range(rng.randint(1, 24))) for _ in range(n)]


@pytest.fixture(scope="module")
def cases():
    rng = random.Random(20261001)
    projects, traces = _strings(rng, 3000), _strings(rng, 3000)
    indexes = [rng.choice([0, 1, 2, 9, 10, 199, 200, 2**31 - 1, 2**31, 2**63]) for _ in range(3000)]
    return list(zip(projects, traces, indexes, strict=True))


# Pins: always 64 lowercase hex, deterministic.
def test_format_and_determinism(cases):
    for p, t, i in cases:
        a = turn_id(p, t, i)
        assert HEX64.match(a) and a == turn_id(p, t, i)


# Pins: distinct (project, trace_id, turn_index) inputs never collide in the sample.
def test_no_collisions_across_distinct_inputs(cases):
    seen = {}
    for p, t, i in cases:
        key = (p, t, i)
        tid = turn_id(*key)
        assert seen.setdefault(tid, key) == key, (seen[tid], key)


# Pins: moving characters between project and trace_id changes the id (no field-boundary ambiguity).
def test_field_boundary_shifts_change_the_id(cases):
    for p, t, i in cases[:500]:
        if len(t) > 1:
            assert turn_id(p, t, i) != turn_id(p + t[0], t[1:], i)


# Pins: the turn index is part of the id, including large values
# (the DB column is int4; ingest must bound it).
def test_turn_index_changes_the_id(cases):
    for p, t, _ in cases[:300]:
        assert len({turn_id(p, t, i) for i in (0, 1, 10, 2**31)}) == 4


# Pins: non-int indexes are rejected with TypeError (float, bool, numeric string).
@pytest.mark.parametrize("bad", [1.0, True, "1", None])
def test_turn_index_must_be_a_real_int(bad):
    with pytest.raises(TypeError):
        turn_id("p", "t", bad)


# Pins (decision, not a bug): Unicode normalisation is NOT applied, so NFC and NFD spellings of the same
# visible name give different ids. The owner should decide whether that is intended.
def test_unicode_normalisation_is_not_applied():
    nfc, nfd = unicodedata.normalize("NFC", "café"), unicodedata.normalize("NFD", "café")
    assert nfc != nfd and turn_id(nfc, "t", 0) != turn_id(nfd, "t", 0)


# Pins: an unencodable string (lone surrogate) raises a ValueError subclass, not a crash of another kind.
def test_lone_surrogate_raises_a_value_error():
    with pytest.raises(ValueError):
        turn_id("p\ud800", "t", 0)
