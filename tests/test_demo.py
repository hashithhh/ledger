"""The one-command demo runs against the real API and a real worker loop, and the gate does what it says."""

import re
import threading

from conftest import live_server

from ledger import demo
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import serve


def _run(db_url, **kw):
    from ledger.api.app import create_app

    scorers = ("tool_call_correctness", "path_efficiency")  # the compose default: no AI judge
    s = Settings(database_url=db_url, scorers=scorers, poll_interval_s=0.02)
    stop = threading.Event()
    lines = []
    with make_pool(s) as pool, live_server(create_app(s)) as base_url:
        pool.wait()
        worker = threading.Thread(
            target=serve, args=(pool, build_handler(s), "demo-worker", s, stop.is_set), daemon=True
        )
        worker.start()
        try:
            code = demo.run(db_url, base_url, "http://shown", say=lines.append, **kw)
        finally:
            stop.set()
            worker.join(10)
    return code, "\n".join(lines)


def test_auto_demo_passes_the_fixed_agent_and_stops_the_broken_one(db_url):
    code, text = _run(db_url, auto=True)
    assert code == 0, text
    found = int(re.search(r"set (\d+) aside", text)[1])
    assert found >= 4 and f"Approved all {found} as tests" in text
    assert f"passed, {found} of {found} tests" in text and f"regressed, {found} of {found} tests fail" in text
    assert "Exit code 0" in text and "Exit code 1" in text


def test_demo_waits_for_you_and_says_so_when_nothing_was_approved(db_url):
    asked = []
    code, text = _run(db_url, auto=False, ask=lambda prompt: asked.append(prompt))
    assert code == 1 and len(asked) == 1
    assert "http://shown/ui/" in text and "ldg_" in text and "nothing to test" in text
