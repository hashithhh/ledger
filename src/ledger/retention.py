"""Erasing stored content: on a schedule (each project's policy) or on request (one trace). ADR-025.

Policies, as an operator writes them:

    never     content is not stored; scoring sees metadata only (the default, ADR-013)
    scored    content is kept until it has been scored and any case it raised has been decided
    30d, 12h  the same, but not before this much time has passed
    forever   content stays until an operator erases it

What erasing removes: the question, answer, retrieved context, tool arguments and results, and every
sentence a scorer wrote about them (a rationale can quote an answer). What stays: score values, versions,
tool names, timings and ids, so history and trends survive. A promoted case keeps the one question the gate
replays and the expected behaviour a person wrote, because those are the test.

A turn is not erased while it is still needed: while a scoring job is open, while a case from it waits for
a reviewer, or while its gate run is going.
"""

from __future__ import annotations

import re

import psycopg

ERASED = "Erased with the turn's content."
BATCH = 500
# A gate run whose client died stays `running`. After this long it no longer protects its turns.
ABANDONED_RUN_S = 86_400
POLICY_RE = re.compile(r"([1-9][0-9]{0,4})([dh])")
UNITS = {"d": 86_400, "h": 3_600}


def parse_policy(text: str) -> tuple[bool, int | None]:
    """Policy text -> (projects.store_content, projects.content_ttl_s)."""
    if text == "never":
        return False, 0  # 0 also clears whatever an earlier policy stored
    if text == "scored":
        return True, 0
    if text == "forever":
        return True, None
    if m := POLICY_RE.fullmatch(text):
        return True, int(m[1]) * UNITS[m[2]]
    raise ValueError(
        f"unknown content policy {text!r}: use never, scored, forever, or a time like 30d or 12h"
    )


def policy_text(store_content: bool, ttl_s: int | None) -> str:
    if not store_content:
        return "never"
    if ttl_s is None:
        return "forever"
    if ttl_s == 0:
        return "scored"
    return f"{ttl_s // 86_400}d" if ttl_s % 86_400 == 0 else f"{ttl_s / 3_600:g}h"


# FOR UPDATE SKIP LOCKED: several workers can sweep at once without waiting for each other.
EXPIRED_SQL = """
SELECT t.turn_id
  FROM turns t JOIN projects p ON p.id = t.project_id
 WHERE t.content_stored
   AND t.created_at <= now() - make_interval(secs => p.content_ttl_s)
   AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.turn_id = t.turn_id AND j.state IN ('queued', 'running'))
   AND NOT EXISTS (SELECT 1 FROM cases c WHERE c.turn_id = t.turn_id AND c.state = 'pending')
   AND NOT EXISTS (SELECT 1 FROM eval_run_attempts a JOIN eval_runs r ON r.id = a.run_id
                    WHERE a.turn_id = t.turn_id AND r.state = 'running'
                      AND r.created_at > now() - make_interval(secs => p.content_ttl_s + %s))
 ORDER BY t.created_at
 LIMIT %s
   FOR UPDATE OF t SKIP LOCKED
"""


def _erase(conn: psycopg.Connection, turn_ids: list[str]) -> int:
    """Erase the content of these turns everywhere it was copied. The caller holds their row locks."""
    erased = conn.execute(
        "UPDATE turns SET input = NULL, output = NULL, retrieved_context = NULL, tool_calls = NULL, "
        "content_stored = false, content_erased_at = now() WHERE turn_id = ANY(%s) AND content_stored",
        (turn_ids,),
    ).rowcount
    conn.execute(
        "UPDATE scores SET rationale = %s, details = '{}' WHERE turn_id = ANY(%s)", (ERASED, turn_ids)
    )
    conn.execute(  # a judge error can quote the reply it could not parse; keep the kind of error only
        "UPDATE jobs SET last_error = split_part(last_error, ':', 1) || ': ' || %s "
        "WHERE turn_id = ANY(%s) AND position(':' in last_error) > 0",
        (ERASED, turn_ids),
    )
    conn.execute(
        "UPDATE cases c SET "
        # The gate reads replay_input when the snapshot holds no question (ADR-013b), so a promoted case
        # stays runnable.
        "replay_input = CASE WHEN c.state <> 'promoted' THEN NULL "
        "  WHEN btrim(coalesce(c.snapshot->>'input', '')) <> '' THEN c.snapshot->>'input' "
        "  ELSE c.replay_input END, "
        "expected_behaviour_draft = %(erased)s, "
        "snapshot = (c.snapshot - ARRAY['input', 'output', 'retrieved_context', 'tool_calls']) "
        "  || jsonb_build_object('content_stored', false, 'content_erased', true, "
        "       'tool_calls_meta', t.tool_calls_meta, "
        "       'score', (c.snapshot->'score') || jsonb_build_object('rationale', %(erased)s::text, "
        "                                                             'details', '{}'::jsonb)) "
        "FROM turns t WHERE t.turn_id = c.turn_id AND c.turn_id = ANY(%(ids)s)",
        {"erased": ERASED, "ids": turn_ids},
    )
    return erased


def sweep(conn: psycopg.Connection, limit: int = BATCH) -> int:
    """Erase one batch of expired turns. Returns how many; fewer than `limit` means none are left."""
    with conn.transaction():
        ids = [r[0] for r in conn.execute(EXPIRED_SQL, (ABANDONED_RUN_S, limit)).fetchall()]
        return _erase(conn, ids) if ids else 0


# The ids Ledger itself put in a gate turn's metadata; everything else there came from the client.
OWN_METADATA = ["ledger_eval_run", "case_id", "attempt"]


def erase_trace(conn: psycopg.Connection, project_id: int, trace_id: str, actor: str, reason: str) -> dict:
    """Erase one trace now, whatever the policy says: for a deletion request about one conversation.

    Unlike expiry this also takes the trace's cases out of the suite, erases the question and the answers
    from gate runs that replayed it, and clears metadata the client sent. Past gate runs keep their verdicts.
    The trace row and its fingerprint stay, so a client that retries the upload is told it was already
    received, and the content does not come back.

    Runs inside the caller's transaction. Raises LookupError if there is no such trace.

    The order matters. Each step locks what the next one reads, so nothing can copy the content in between:
    turns, then their jobs (a worker still scoring one loses its lease, and with it its result, by the fence
    of ADR-011), then cases (a gate run being created waits), then the runs' copies (a result being posted
    waits), and only then the turns those runs produced.
    """
    turns = _ids(
        conn,
        "SELECT turn_id FROM turns WHERE project_id = %s AND trace_id = %s ORDER BY turn_id FOR UPDATE",
        (project_id, trace_id),
    )
    if not turns:
        raise LookupError(trace_id)
    _cancel_jobs(conn, turns)
    found = conn.execute(
        "SELECT id, state IN ('pending', 'promoted') FROM cases WHERE turn_id = ANY(%s) "
        "ORDER BY id FOR UPDATE",
        (turns,),
    ).fetchall()
    cases, withdrawn = [r[0] for r in found], [r[0] for r in found if r[1]]
    conn.execute(
        "UPDATE cases SET state = 'discarded', replay_input = NULL, decided_by = %s, decided_at = now(), "
        "decision_reason = %s "
        "WHERE id = ANY(%s)",
        (actor, f"content erased: {reason}", withdrawn),
    )
    # Without a signature a case no longer hides later failures of the same shape as its duplicates.
    conn.execute(
        "UPDATE cases SET expected_behaviour = NULL, signature = NULL WHERE id = ANY(%s)",
        (cases,),
    )
    # NULL makes the case unrunnable in a run that is still going, so no new answer can be posted for it.
    conn.execute(
        "UPDATE eval_run_cases c SET expected_behaviour = %s, "
        "input = CASE WHEN r.state = 'running' THEN NULL ELSE %s END "
        "FROM eval_runs r WHERE r.id = c.run_id AND c.case_id = ANY(%s)",
        (ERASED, ERASED, cases),
    )
    replays = _ids(
        conn,
        "SELECT t.turn_id FROM turns t JOIN eval_run_attempts a ON a.turn_id = t.turn_id "
        "WHERE a.case_id = ANY(%s) ORDER BY t.turn_id FOR UPDATE OF t",
        (cases,),
    )
    _cancel_jobs(conn, replays)
    everything = turns + replays
    erased = _erase(conn, everything)
    conn.execute(
        "UPDATE eval_run_attempts SET agent_error = %s WHERE turn_id = ANY(%s) AND agent_error IS NOT NULL",
        (ERASED, everything),
    )
    keep = (
        "coalesce((SELECT jsonb_object_agg(key, value) FROM jsonb_each(metadata) WHERE key = ANY(%s)), '{}')"
    )
    conn.execute(f"UPDATE turns SET metadata = {keep} WHERE turn_id = ANY(%s)", (OWN_METADATA, everything))  # noqa: S608
    conn.execute(
        f"UPDATE traces SET metadata = {keep} WHERE project_id = %s AND trace_id = %s",  # noqa: S608
        (OWN_METADATA, project_id, trace_id),
    )
    conn.execute("UPDATE cases SET snapshot = snapshot || '{\"metadata\": {}}' WHERE id = ANY(%s)", (cases,))
    return {
        "turns": len(turns),
        "gate_replays": len(replays),
        "had_content": erased,
        "cases_withdrawn": len(withdrawn),
    }


def _ids(conn: psycopg.Connection, query: str, params: tuple) -> list:
    return [r[0] for r in conn.execute(query, params).fetchall()]


def _cancel_jobs(conn: psycopg.Connection, turn_ids: list[str]) -> None:
    conn.execute(
        "UPDATE jobs SET state = 'dead', locked_by = NULL, locked_at = NULL, last_error = %s, "
        "updated_at = now() WHERE turn_id = ANY(%s) AND state IN ('queued', 'running')",
        (ERASED, turn_ids),
    )
