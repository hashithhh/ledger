#!/usr/bin/env bash
# EXPLORATORY Linux loaded probe for Amendment 5. NOT EVIDENCE for L8/L9/L10.
set -u
MODEL=ledger-judge-qwen3-4b-8k
URL=http://127.0.0.1:11434
LOOP="-lms 250"          # brief: LOOP="-l 1"
OUT=scratchpad/linux-probe/loaded-$(date +%Y%m%dT%H%M%S)
FIELDS=timestamp,pstate,clocks.current.sm,clocks.current.memory,power.draw,enforced.power.limit,temperature.gpu,memory.used,memory.total,utilization.gpu,clocks_event_reasons.active

[ "$(cat /sys/class/power_supply/ACAD/online)" = 1 ] || { echo "REFUSE: charger not online"; exit 2; }
[ "$(systemctl is-active auto-power-profile.timer)" = inactive ] || { echo "REFUSE: stop auto-power-profile.timer first"; exit 2; }
PS_JSON=$(curl -sS "$URL/api/ps") || { echo "REFUSE: Ollama not reachable"; exit 2; }
case "$PS_JSON" in *'"name"'*) echo "REFUSE: a model is loaded"; exit 2;; esac
mkdir -p "$OUT/req" && cp "$0" "$OUT/loaded-probe.sh"

cat > "$OUT/body.json" <<'EOF'
{"model":"ledger-judge-qwen3-4b-8k","prompt":"Wake calibration: Explain how a computer executes a program, in about 300 words. Use concrete examples and complete sentences. Continue until the explanation is complete.","stream":true,"raw":false,"keep_alive":"10m","options":{"num_ctx":8192,"seed":1,"temperature":0,"num_predict":400,"num_gpu":-1}}
EOF

phase() { echo "$1,$EPOCHREALTIME" >> "$OUT/phases.csv"; }
state() {  # $1 = label
  { echo "## $1 $EPOCHREALTIME $(date '+%Y-%m-%d %H:%M:%S %z')"
    echo "ac_online=$(cat /sys/class/power_supply/ACAD/online)"
    echo "battery=$(cat /sys/class/power_supply/BAT1/status) $(cat /sys/class/power_supply/BAT1/capacity)"
    echo "ppd=$(powerprofilesctl get)"
    echo "platform_profile=$(cat /sys/firmware/acpi/platform_profile)"
    echo "timer=$(systemctl is-active auto-power-profile.timer)"
    echo "nvidia_powerd=$(systemctl is-active nvidia-powerd.service)"
    grep -E '^(MemTotal|MemFree|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo
  } >> "$OUT/state.txt"
  curl -sS "$URL/api/ps" > "$OUT/api-ps-$1.json"
  ollama ps > "$OUT/ollama-ps-$1.txt" 2>&1
  nvidia-smi --query-compute-apps=timestamp,pid,process_name,used_gpu_memory --format=csv > "$OUT/compute-apps-$1.csv" 2>&1
}
req() {  # $1 = label
  local t0=$EPOCHREALTIME rc
  curl -sS -N --max-time 120 -H 'Content-Type: application/json' -d @"$OUT/body.json" -o "$OUT/req/$1.ndjson" "$URL/api/generate"; rc=$?
  echo "$1,$t0,$EPOCHREALTIME,$rc" >> "$OUT/requests.csv"
}
host_loop() {
  local ac pp k v _ mem
  while :; do
    read -r ac < /sys/class/power_supply/ACAD/online
    read -r pp < /sys/firmware/acpi/platform_profile
    while read -r k v _; do [ "$k" = MemAvailable: ] && mem=$v; done < /proc/meminfo
    printf '%s,%s,%s,%s\n' "$EPOCHREALTIME" "$ac" "$pp" "$mem"
    sleep 1
  done
}

# One-time identity record (also re-captures the 18:08 snapshots, now with AC state).
{ uname -r; cat /etc/os-release; cat /proc/driver/nvidia/version
  echo "session=${XDG_SESSION_TYPE:-unset}"
  cat /sys/devices/system/cpu/cpufreq/policy*/scaling_driver | sort -u
  cat /sys/devices/system/cpu/cpufreq/policy*/scaling_governor | sort -u
  cat /sys/devices/system/cpu/cpufreq/policy*/energy_performance_preference | sort -u
  cat /sys/firmware/acpi/platform_profile_choices
  for f in /proc/driver/nvidia/gpus/*/power; do echo "## $f"; cat "$f"; done
} > "$OUT/identity.txt" 2>&1
nvidia-smi -q > "$OUT/nvidia-q.txt" 2>&1
nvidia-smi --query-gpu=name,driver_version,memory.total,power.default_limit,power.max_limit,enforced.power.limit,clocks.max.sm,clocks.max.memory --format=csv > "$OUT/hardware.csv" 2>&1
ollama --version > "$OUT/ollama-version.txt" 2>&1
curl -sS "$URL/api/version" > "$OUT/api-version.json"
curl -sS "$URL/api/tags" > "$OUT/api-tags.json"
curl -sS "$URL/api/show" -d "{\"model\":\"$MODEL\"}" > "$OUT/api-show.json"
ollama show "$MODEL" --parameters > "$OUT/show-parameters.txt" 2>&1
ollama show "$MODEL" --modelfile > "$OUT/show-modelfile.txt" 2>&1
journalctl -u ollama -b 0 --no-pager -o short-iso | grep -E 'server config|Listening|inference compute' > "$OUT/ollama-journal-start.txt" 2>&1

nvidia-smi --query-gpu=$FIELDS --format=csv $LOOP -f "$OUT/gpu.csv" & GPU_PID=$!
nvidia-smi pmon -d 1 -s um -o DT -f "$OUT/pmon.txt" & PMON_PID=$!
host_loop > "$OUT/host.csv" & HOST_PID=$!
trap 'kill $GPU_PID $PMON_PID $HOST_PID 2>/dev/null' EXIT

phase idle_unloaded; state 0-preload; sleep 60
phase cold; req cold; state 1-loaded
phase warm_300s; end=$((SECONDS+300)); n=0
while [ "$SECONDS" -lt "$end" ]; do n=$((n+1)); req "$(printf 'w%03d' "$n")"; done
phase block_36; for i in $(seq 1 36); do req "$(printf 's%02d' "$i")"; done
phase idle_resident; state 2-after-load; sleep 60
phase after_idle; req after-idle-60s; state 3-after-idle
phase unload; ollama stop "$MODEL"; state 4-unloaded
sleep 300
phase end; state 5-end
journalctl -u ollama -b 0 --no-pager -o short-iso --since "-30min" > "$OUT/ollama-journal-run.txt" 2>&1
kill $GPU_PID $PMON_PID $HOST_PID 2>/dev/null; wait 2>/dev/null
( cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
echo "done: $OUT"
