# queue.py — answers

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

**C1.** With plain `FOR UPDATE` every concurrent claimer picks the same oldest row and blocks on its lock until the
first commits, so claims serialise. `SKIP LOCKED` (`src/ledger/queue.py:40`) makes the others take the next
unlocked row: throughput scales with workers. Fairness cost: strict FIFO by `id` (`:38`) holds only for a single
claimer; under concurrency an older row that is momentarily locked is skipped, and a reclaimed expired job (old `id`)
jumps ahead of newer queued ones. Pinned by `tests/test_queue.py:71` (skips a locked row) and `:96`.

**C2.** (Visibility timeout 300 s, the default, `src/ledger/config.py:21`.) t=0: W1 claims: `running`, `attempts=1`,
`locked_by=W1`, `locked_at=t0` (`queue.py:42-47`), committed (`:53`). t≥300: any claimer's `CLAIM_SQL` matches
`state='running' AND locked_at < now() - 300 s AND attempts < max_attempts` (`:35-37`) → W2 reclaims: `attempts=2`,
`locked_by=W2`. W2 scores and completes. t=400: W1 resumes; `run_once` opens one transaction for persist + complete
(`src/ledger/worker.py:39-42`); `complete` requires `locked_by=W1 AND attempts=1` (`queue.py:61`), matches 0 rows →
`LeaseLost` (`:64-65`); the transaction rolls back, including W1's score insert; the worker logs and discards
(`worker.py:43-44`). Even if W1's score insert had run first, the unique key (C5) would make it a no-op. Pinned by
`tests/test_queue_hardening.py:43,119`.

**C3.** Claim requires `attempts < max_attempts` (`queue.py:35`); reap requires `attempts >= max_attempts`
(`:98`). If they overlapped, a final-attempt zombie could be reclaimed (exceeding the cap, a sixth attempt), or be
reaped to `dead` while another worker had just claimed it, which then completes a dead job or loses its fence.
Pinned by `tests/test_queue_hardening.py:91`.

**C4.** The worker name is `hostname:pid` (`src/ledger/worker.py:101`). The same process can lose its lease and later
reclaim the same job (or a restarted container can reuse a hostname and pid); the name then matches although the
lease is new. The attempt count changes on every claim (`queue.py:43`), so `(locked_by, attempts)` identifies one
lease exactly. Pinned by `tests/test_review_queue.py:100`.

**C5.** (1) Leases with a visibility timeout: a killed worker's job becomes claimable again (`queue.py:37`), so
nothing is lost. (2) Fencing plus persist-and-complete in one transaction (`queue.py:58-65`, `worker.py:39-42`): a
stale worker cannot commit a score. (3) Idempotent score writes: `UNIQUE (turn_id, scorer, scorer_version)`
(`migrations/versions/0004_scores.py:33`) with `ON CONFLICT DO NOTHING` (`src/ledger/scoring.py:56-58`). Enqueue's
own idempotency (`queue.py:117`) keeps a replay from adding a second job.

**H1.** `claim` runs in `with conn.transaction()` and returns (`queue.py:51-55`), so the lease is visible to everyone
and the row lock is released before the slow judge call. If the claim transaction stayed open: a worker crash would
roll back the claim itself, so `attempts` would never count the crashed try and a poison job could crash workers
forever without reaching the cap; and every in-flight job would pin an open transaction and a connection.

**H2.** `state = 'running' AND locked_at < now() - make_interval(secs => vt) AND attempts < max_attempts`
(`queue.py:35-37`). On reclaim: `attempts = attempts + 1`, `locked_by` = the new worker, `locked_at = now()`
(`:43-44`). The old worker's next `complete`, `fail` or `dead` (`:58-90`) matches 0 rows (its `attempts` is stale)
and raises `LeaseLost`.

**H3.** (1) `complete` is fenced (`queue.py:61`) and runs in the same transaction as the persist step
(`worker.py:39-42`): `LeaseLost` rolls the score back. (2) The score insert is idempotent on
`(turn_id, scorer, scorer_version)` (`scoring.py:53-61`; `0004_scores.py:33`). (3) A case is proposed only when the
insert created a new row (`scoring.py:96`), so even a duplicate delivery cannot propose a second case. Pinned by
`tests/test_review_queue.py:140` and `tests/test_queue_hardening.py:119,136`.

**H4.** `visible_at = now() + backoff × 2^(attempts − 1)` (`queue.py:72`): after attempt 1 → 5 s, 2 → 10 s,
3 → 20 s, 4 → 40 s; attempt 5 fails to `dead` (`:71`). A cap of 0 would make `attempts < max_attempts` false from the
start: the job could never be claimed or reaped and would sit `queued` in the backlog forever, inflating saturation.
The `CHECK (max_attempts > 0)` (`migrations/versions/0003_jobs.py:28`) prevents it; run 5 pinned that enqueue refuses
0 and −1 (`tests/test_review_adversarial.py`, `test_max_attempts_below_1_is_refused_at_enqueue`).

**H5.** `backlog` counts `state IN ('queued','running')` (`queue.py:124`). The crashed worker's job stays `running`
until something changes it, and claim will never take it (cap reached), so only `reap` (`:93-102`) moves it to
`dead`. `reap` runs at the start of every `run_once` (`worker.py:33`), so the zombie counts until some worker polls
after its lease expired. With no worker running, it counts forever. Pinned by `tests/test_review_queue.py:119`.
