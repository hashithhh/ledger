# L7 re-run: source of the stray `ConnectionResetError` traceback — reproduction (2026-10-02)

**Status: VERIFIED (mechanism).** The L7 re-run (2026-10-01, `docs/results/l7-2026-10-01.json`) printed one
`ConnectionResetError` (WinError 10054) traceback framed by dashed lines; its source was recorded as UNVERIFIED.

## Reproduction

Same server class as the L7 harness (`ledger.bench.fake_judge_server.start_fake_judge`, a `ThreadingHTTPServer`
in the harness process); the client is a separate Python process, killed with `Popen.kill()` (TerminateProcess,
as L7 kills workers) while the server sleeps in its reply delay. No Docker, no database, no judge; run
2026-10-01 ~21:5xZ (2026-10-02 ~03:2x IST) with the repo `.venv`, Windows 11.

```
control: client completes: 5 trials -> tracebacks=0, ConnectionResetError=0, ConnectionAbortedError=0, BrokenPipeError=0, 'Exception occurred during processing'=0
client killed during the server's delay: 5 trials -> tracebacks=5, ConnectionResetError=5, ConnectionAbortedError=0, BrokenPipeError=0, 'Exception occurred during processing'=5
   first lines: ['----------------------------------------', "Exception occurred during processing of request from ('127.0.0.1', 59649)"] ... last: ['ConnectionResetError: [WinError 10054] An existing connection was forcibly closed by the remote host', '----------------------------------------']
```

## Conclusion

When a worker is killed while the fake judge is replying, the server's write hits a reset socket and
`socketserver.BaseServer.handle_error` prints exactly this traceback (dashed frame, "Exception occurred during
processing of request", `ConnectionResetError: [WinError 10054]`) to the harness's stderr. This matches the L7
re-run's traceback, and that run's workers' log was empty (0 bytes), so the harness process is the only stderr
that could carry it. It is a by-product of the kill, handled by the server thread; it does not affect the job (the
lease expires and the job is reclaimed) and does not change the L7 result (0 lost / 0 double-scored).
Not directly observed: that the single L7 instance came from this path rather than another reset; no other
source exists in that process.

## Script (as run)

```python
# Chunk L repro: does killing a client mid-request make the fake judge server (in this process) print a
# ConnectionResetError traceback? Same server class as the L7 harness; client = a separate python process.
import contextlib, io, subprocess, sys, time
sys.path.insert(0, r"D:\PROJECTS\Ledger\src")
from ledger.bench.fake_judge_server import start_fake_judge

CLIENT = r'''
import json, sys, urllib.request
req = urllib.request.Request(sys.argv[1] + "/chat/completions", data=json.dumps(
    {"model": "m", "messages": [{"role": "user", "content": "hi"}]}).encode(), headers={"Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=30).read()
'''

def trial(srv, kill_after):
    p = subprocess.Popen([sys.executable, "-c", CLIENT, srv.url])
    if kill_after is None:
        p.wait(30)
    else:
        time.sleep(kill_after)
        p.kill()   # TerminateProcess on Windows, as in the L7 harness
        p.wait(10)
    time.sleep(1.2)  # let the server finish its delayed write

for label, kill_after, delay in (("control: client completes", None, (0.5, 0.5)),
                                 ("client killed during the server's delay", 0.3, (1.0, 1.0))):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        srv = start_fake_judge(delay_s=delay)
        try:
            for _ in range(5):
                trial(srv, kill_after)
        finally:
            srv.stop()
    err = buf.getvalue()
    print(f"{label}: 5 trials -> tracebacks={err.count('Traceback')}, ConnectionResetError={err.count('ConnectionResetError')}, "
          f"ConnectionAbortedError={err.count('ConnectionAbortedError')}, BrokenPipeError={err.count('BrokenPipeError')}, "
          f"'Exception occurred during processing'={err.count('Exception occurred during processing of request')}")
    if err:
        lines = [l for l in err.splitlines() if l.strip()]
        print("   first lines:", lines[:2], "... last:", lines[-2:])
```
