"""ACCEPTANCE TESTS for the trace identity function (vault item 1.2, owner-owned).

turn_id = hash(project, trace_id, turn_index). These tests are the source of truth:
the owner rewrites src/ledger/identity.py until they pass. Ingest idempotency and the
L7 crash test both rest on this function being stable, so it is frozen by a golden vector.
"""

import re

import pytest

from ledger.identity import turn_id

HEX64 = re.compile(r"^[0-9a-f]{64}$")


def test_is_64_lowercase_hex():
    assert HEX64.match(turn_id("demo", "trace-1", 0))


def test_is_deterministic():
    assert turn_id("demo", "trace-1", 3) == turn_id("demo", "trace-1", 3)


@pytest.mark.parametrize(
    "other",
    [("demo2", "trace-1", 0), ("demo", "trace-2", 0), ("demo", "trace-1", 1)],
)
def test_changes_when_any_component_changes(other):
    assert turn_id("demo", "trace-1", 0) != turn_id(*other)


@pytest.mark.parametrize(
    "a,b",
    [
        (("a:b", "c", 0), ("a", "b:c", 0)),  # separator characters cannot shift between fields
        (("a|b", "c", 0), ("a", "b|c", 0)),
        (("ab", "c", 0), ("a", "bc", 0)),  # plain concatenation must not collide
        (("a", "b1", 0), ("a", "b", 10)),  # trace_id digits cannot bleed into turn_index
        (("a\x00", "b", 0), ("a", "\x00b", 0)),
    ],
)
def test_no_ambiguity_between_fields(a, b):
    assert turn_id(*a) != turn_id(*b)


def test_unicode_is_hashed_as_utf8_bytes():
    assert HEX64.match(turn_id("projé", "trace-ü", 0))
    assert turn_id("projé", "trace-ü", 0) != turn_id("proje", "trace-u", 0)


@pytest.mark.parametrize("bad", [-1, True, 1.0, "0", None])
def test_rejects_invalid_turn_index(bad):
    with pytest.raises((TypeError, ValueError)):
        turn_id("demo", "trace-1", bad)


@pytest.mark.parametrize("field", ["project", "trace_id"])
def test_rejects_empty_or_non_string_names(field):
    args = {"project": "demo", "trace_id": "trace-1", "turn_index": 0}
    for bad in ("", None, 5):
        with pytest.raises((TypeError, ValueError)):
            turn_id(**{**args, field: bad})


def test_golden_vector_is_frozen():
    """Changing this value re-identifies every stored turn. Change only with a migration plan."""
    assert turn_id("demo", "trace-1", 0) == GOLDEN


# Frozen from the draft implementation on 2026-09-30 (length-prefixed SHA-256, domain tag v1).
# The owner may choose a different encoding ONLY before any real data exists; then re-freeze here.
GOLDEN = "1637c154b0f6693f76cdb3ed9c4b1c167527565c07153dcf589f93f6de4ad3bc"
