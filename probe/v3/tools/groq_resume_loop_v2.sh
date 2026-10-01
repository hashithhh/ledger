#!/bin/bash
# v2 (owner correction 2026-10-02): a 400 json_validate_failed never stops the loop; the wrapper skips keys with
# two 400s. Stop on: completion, watchdog memory stop, a non-400 error, after-retry 400 keys > 66 (rate > 0.10 of
# 660), or two consecutive segments with no new completed row.
SP="/c/Users/hashi/AppData/Local/Temp/claude/D--PROJECTS-Ledger/3fc66384-c190-4640-9a71-a777d237a693/scratchpad"
WP='C:\Users\hashi\AppData\Local\Temp\claude\D--PROJECTS-Ledger\3fc66384-c190-4640-9a71-a777d237a693\scratchpad\watchdog.ps1'
PY=/d/PROJECTS/Ledger/probe/.venv/Scripts/python.exe
CALLS='D:\PROJECTS\Ledger\probe\v3\results\calls.jsonl'
stats() { $PY -c "
import json,collections
c=collections.Counter(); done=set()
for l in open(r'$CALLS',encoding='utf-8'):
    if l.strip():
        r=json.loads(l)
        if r['judge']!='api': continue
        if r['status'] in ('ok','parse_failure'): done.add(r['key'])
        elif r['status']=='http_error' and 'json_validate_failed' in str(r.get('error','')): c[r['key']]+=1
print(len(done), sum(1 for k,n in c.items() if n>=2 and k not in done))"; }
noprog=0; prev=$(stats | cut -d' ' -f1)
for i in $(seq 1 80); do
  echo "$(date -u +%FT%TZ) v2 segment $i start (api completed $prev)" >> "$SP"/groq_loop.log
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$WP" -Judge api
  cp "$SP"/run_api.out.log "$SP"/run_api.out.v2seg$i.log; cp "$SP"/run_api.err.log "$SP"/run_api.err.v2seg$i.log
  read cur dbl < <(stats)
  if grep -q "run complete\|nothing to do" "$SP"/run_api.out.log; then echo "$(date -u +%FT%TZ) COMPLETE (api completed $cur, double-400 keys $dbl)" >> "$SP"/groq_loop.log; exit 0; fi
  if tail -2 "$SP"/watchdog_api.log | grep -q "STOP available"; then echo "$(date -u +%FT%TZ) STOP watchdog memory" >> "$SP"/groq_loop.log; exit 3; fi
  if ! grep -q "json_validate_failed" "$SP"/run_api.err.log; then echo "$(date -u +%FT%TZ) STOP non-400 error (run_api.err.v2seg$i.log)" >> "$SP"/groq_loop.log; exit 4; fi
  if [ "$dbl" -gt 66 ]; then echo "$(date -u +%FT%TZ) STOP after-retry 400 keys $dbl > 66" >> "$SP"/groq_loop.log; exit 5; fi
  if [ "$cur" -le "$prev" ]; then noprog=$((noprog+1)); else noprog=0; fi
  if [ "$noprog" -ge 2 ]; then echo "$(date -u +%FT%TZ) STOP no progress in 2 segments" >> "$SP"/groq_loop.log; exit 6; fi
  key=$(grep -o 'INTERRUPTED at [^:]*' "$SP"/run_api.err.log | sed 's/INTERRUPTED at //')
  echo "$(date -u +%FT%TZ) 400 json_validate_failed at $key; continuing (api completed $cur, double-400 keys $dbl)" >> "$SP"/groq_loop.log
  prev=$cur
done
echo "$(date -u +%FT%TZ) STOP loop limit" >> "$SP"/groq_loop.log; exit 7
