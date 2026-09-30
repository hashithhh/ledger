"""L4b candidate signatures (bench-only). No database: snapshots are built in memory."""

from ledger.bench.l4b import SaltedSeededAgent, split_of
from ledger.bench.l4b_signatures import (
    answer_support,
    candidates,
    features,
    question_match,
    sig_s1,
    sig_s2,
    sig_v1,
    stems,
    unsupported_numbers,
)
from ledger.dedup import structural_signature

CTX = ["Refunds are issued within 14 days of the return being received at the warehouse."]
CALLS = [
    {"name": "search_handbook", "arguments": {"query": "q"}, "result": {}, "error": None, "duration_ms": 0.0}
]
VAGUE = "I'm not certain about that. Please check the handbook or ask a team lead."


def snap(answer, question="How many days until a refund is issued?", ctx=CTX, root="x", stored=True):
    s = {
        "content_stored": stored,
        "score": {"scorer": "task_completion", "value": 0.0, "rationale": "judge text", "details": None},
        "metadata": {"agent": {"seeded": [root]}, "doc_id": "d1"},
    }
    if stored:
        s.update(input=question, output=answer, retrieved_context=ctx, tool_calls=CALLS)
    else:
        s["tool_calls_meta"] = [{"name": "search_handbook", "error": False, "duration_ms": 0.0}]
    return s


def test_features_drop_metadata_and_rationale():
    f = features(snap("Refunds are issued within 14 days."))
    assert "metadata" not in f and "rationale" not in f["score"]
    assert f["score"] == {"scorer": "task_completion", "details": None}


def test_same_features_different_root_give_same_signature():
    a = features(snap("Refunds are issued within 14 days.", root="r1"))
    b = features(snap("Refunds are issued within 14 days.", root="r2"))
    assert sig_s1(a, 0.3, 0.8) == sig_s1(b, 0.3, 0.8)
    assert sig_s2(a, 0.3, 0.8, 0.4) == sig_s2(b, 0.3, 0.8, 0.4)


def test_sig_v1_matches_production_structural_signature():
    s = snap("anything")
    assert sig_v1(features(s)) == structural_signature(s)


def test_stems_and_buckets():
    assert stems("Refunds issued, returning!") == {"refund", "issu", "return"}
    assert answer_support(features(snap("Refunds are issued within 14 days.")), 0.3, 0.8) == "full"
    assert answer_support(features(snap(VAGUE)), 0.3, 0.8) == "none"
    assert answer_support(features(snap("")), 0.3, 0.8) == "empty"


def test_unsupported_numbers():
    assert unsupported_numbers(features(snap("Refunds are issued within 151 days.")))
    assert not unsupported_numbers(features(snap("Refunds are issued within 14 days.")))


def test_question_match_low_for_unrelated_context():
    assert question_match(features(snap("x", question="What is the parental leave policy?")), 0.4) == "low"


def test_content_features_split_roots_that_share_a_tool_trace():
    good = features(snap("Refunds are issued within 14 days."))
    halluc = features(snap("Refunds are issued within 151 days."))
    vague = features(snap(VAGUE))
    assert sig_v1(good) == sig_v1(halluc) == sig_v1(vague)  # the L4 collision
    assert len({sig_s1(x, 0.3, 0.8) for x in (good, halluc, vague)}) == 3


def test_metadata_only_reduces_to_v1_parts():
    f = features(snap(None, stored=False))
    assert sig_s1(f, 0.3, 0.8).split(":")[1] == sig_v1(f).split(":")[1]


def test_grid_order_is_s1_first_and_complete():
    names = [n for n, _, _ in candidates()]
    assert names[0] == "S1" and names.count("S1") == 16 and names.count("S2") == 16 * 5


def test_split_and_salted_agent_are_deterministic():
    assert split_of("q-001") == split_of("q-001")
    a, b = SaltedSeededAgent(["prompt_change"], 0.25, "s1"), SaltedSeededAgent(["prompt_change"], 0.25, "s2")
    ids = [f"q-{i:03d}" for i in range(200)]
    hits_a = {i for i in ids if a.affected(i)}
    assert hits_a == {i for i in ids if a.affected(i)} and hits_a != {i for i in ids if b.affected(i)}
