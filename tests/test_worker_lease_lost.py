"""worker.run_once when the lease is lost at each write, and worker.main wiring (non-owner module).

Added 2026-10-02 from the coverage gaps (worker.py lines 44, 50-51, 57-58, 94-118). No database: the queue
calls are replaced inside ledger.worker only (queue.py, an OWNER module, is not touched). Real-database lease
behaviour is pinned by tests/test_queue_hardening.py and measured by L7.
"""

import contextlib
import logging

import pytest

from ledger import worker
from ledger.config import Settings
from ledger.queue import Job, LeaseLost
from ledger.scorers.base import NotScorable

SETTINGS = Settings.from_env({"LEDGER_DATABASE_URL": "postgresql://unused/x"})


class _Conn:
    def transaction(self):
        return contextlib.nullcontext()


class _Pool:
    def connection(self):
        return contextlib.nullcontext(_Conn())


def _job():
    return Job(id=7, turn_id="t" * 64, scorer="path_efficiency", attempts=1, worker="w1")


def _lose(*_args, **_kwargs):
    raise LeaseLost("someone else holds it")


@pytest.fixture
def queue_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "reap", lambda conn, t: calls.append("reap"))
    monkeypatch.setattr(worker, "claim", lambda conn, w, t: calls.append("claim") or _job())
    for name in ("complete", "dead", "fail"):
        monkeypatch.setattr(worker, name, lambda *a, _n=name, **k: calls.append(_n))
    return calls


def test_lease_lost_on_complete_discards_the_result(monkeypatch, queue_calls, caplog):
    persisted = []
    monkeypatch.setattr(worker, "complete", _lose)
    with caplog.at_level(logging.WARNING, logger=worker.log.name):
        handler = lambda c, j: lambda conn: persisted.append(1)  # noqa: E731
        assert worker.run_once(_Pool(), handler, "w1", SETTINGS) is True
    assert "lease lost on job 7; result discarded" in caplog.text
    assert persisted == [1]  # persist ran inside the transaction that complete() then aborted


def test_lease_lost_while_dead_lettering_is_logged_not_raised(monkeypatch, queue_calls, caplog):
    monkeypatch.setattr(worker, "dead", _lose)

    def handler(conn, job):
        raise NotScorable("content not stored")

    with caplog.at_level(logging.WARNING, logger=worker.log.name):
        assert worker.run_once(_Pool(), handler, "w1", SETTINGS) is True
    assert "lease lost on job 7 while dead-lettering" in caplog.text


def test_lease_lost_while_recording_failure_is_logged_not_raised(monkeypatch, queue_calls, caplog):
    monkeypatch.setattr(worker, "fail", _lose)

    def handler(conn, job):
        raise RuntimeError("judge exploded")

    with caplog.at_level(logging.WARNING, logger=worker.log.name):
        assert worker.run_once(_Pool(), handler, "w1", SETTINGS) is True
    assert "lease lost on job 7 while recording failure" in caplog.text


def test_main_wires_settings_handler_pool_and_serve(monkeypatch):
    events = []

    class FakePool:
        def open(self, wait, timeout):
            events.append(("open", wait, timeout))

        def close(self):
            events.append("close")

    monkeypatch.setattr(worker.Settings, "from_env", classmethod(lambda cls, env=None: SETTINGS))
    monkeypatch.setattr("ledger.scoring.build_handler", lambda s: "HANDLER")
    monkeypatch.setattr(worker, "make_pool", lambda s: FakePool())
    monkeypatch.setattr(worker.signal, "signal", lambda *a: events.append("signal"))

    def fake_serve(pool, handler, worker_id, settings, should_stop):
        events.append(("serve", handler, should_stop()))

    monkeypatch.setattr(worker, "serve", fake_serve)
    assert worker.main([]) == 0
    assert events == ["signal", "signal", ("open", True, 60), ("serve", "HANDLER", False), "close"]


def test_main_closes_the_pool_when_serve_raises(monkeypatch):
    closed = []

    class FakePool:
        def open(self, wait, timeout):
            pass

        def close(self):
            closed.append(True)

    monkeypatch.setattr(worker.Settings, "from_env", classmethod(lambda cls, env=None: SETTINGS))
    monkeypatch.setattr("ledger.scoring.build_handler", lambda s: None)
    monkeypatch.setattr(worker, "make_pool", lambda s: FakePool())
    monkeypatch.setattr(worker.signal, "signal", lambda *a: None)
    monkeypatch.setattr(worker, "serve", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    with pytest.raises(RuntimeError, match="bug"):
        worker.main([])
    assert closed == [True]
