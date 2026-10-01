#!/bin/bash
# Resume the Groq arm after HTTP 400 json_validate_failed stops. One resume per failing key (= the
# pre-registered single retry); a second 400 on the same key, or any other error, stops the loop.
SP="/c/Users/hashi/AppData/Local/Temp/claude/D--PROJECTS-Ledger/3fc66384-c190-4640-9a71-a777d237a693/scratchpad"
WP='C:\Users\hashi\AppData\Local\Temp\claude\D--PROJECTS-Ledger\3fc66384-c190-4640-9a71-a777d237a693\scratchpad\watchdog.ps1'
seen="$SP/groq_400_keys.txt"
grep -o 'INTERRUPTED at [^:]*' "$SP"/run_api.err.seg1.log | sed 's/INTERRUPTED at //' >> "$seen"
for i in $(seq 2 60); do
  echo "$(date -u +%FT%TZ) segment $i start" >> "$SP"/groq_loop.log
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$WP" -Judge api
  cp "$SP"/run_api.out.log "$SP"/run_api.out.seg$i.log; cp "$SP"/run_api.err.log "$SP"/run_api.err.seg$i.log
  if grep -q "run complete\|nothing to do" "$SP"/run_api.out.log; then echo "$(date -u +%FT%TZ) COMPLETE after segment $i" >> "$SP"/groq_loop.log; exit 0; fi
  if grep -q "STOP available" <(tail -2 "$SP"/watchdog_api.log); then echo "$(date -u +%FT%TZ) STOP watchdog memory" >> "$SP"/groq_loop.log; exit 3; fi
  key=$(grep -o 'INTERRUPTED at [^:]*' "$SP"/run_api.err.log | sed 's/INTERRUPTED at //')
  if [ -z "$key" ] || ! grep -q "json_validate_failed" "$SP"/run_api.err.log; then echo "$(date -u +%FT%TZ) STOP other error (see run_api.err.seg$i.log)" >> "$SP"/groq_loop.log; exit 4; fi
  if grep -qxF "$key" "$seen"; then echo "$(date -u +%FT%TZ) STOP second 400 on same key $key" >> "$SP"/groq_loop.log; exit 5; fi
  echo "$key" >> "$seen"; echo "$(date -u +%FT%TZ) 400 json_validate_failed at $key; resuming" >> "$SP"/groq_loop.log
done
echo "$(date -u +%FT%TZ) STOP loop limit" >> "$SP"/groq_loop.log; exit 6
