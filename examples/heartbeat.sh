#!/usr/bin/env bash
# Generic resident command (non-AI) for the demo/example.  It behaves like a long-running process:
# it logs a tick every 15s, reads the previous block's log, and exits cleanly
# on SIGTERM.  Replace it with any command/workflow you want to run repeatedly/unlimited:
#   a shell script, a service, or e.g. gh workflow run <workflow>.  Hermes is
#   only one example. Keep the environment contract in docs/USAGE.md.
set -euo pipefail

BLOCK_INDEX="${BLOCK_INDEX:-0}"
RUN_DIR="${RUN_DIR:-$PWD/run}"
DEMO_FAIL_BLOCK="${DEMO_FAIL_BLOCK:--1}"  # -1 = never; otherwise a 0-based block index
DEMO_TICKS="${DEMO_TICKS:-0}"
mkdir -p "$RUN_DIR"

LOG="$RUN_DIR/block-${BLOCK_INDEX}.log"
AGENT_HEARTBEAT="$RUN_DIR/agent-heartbeat.log"

if [ "$DEMO_FAIL_BLOCK" -ge 0 ] 2>/dev/null && [ "$DEMO_FAIL_BLOCK" = "$BLOCK_INDEX" ]; then
  echo "block=$BLOCK_INDEX level=ERROR message=intentional demo failure" | tee -a "$LOG" >&2
  exit 1
fi

# Find the most recent other block log; this is what proves cross-block state.
PREV_LOG="$(ls -1 "$RUN_DIR"/block-*.log 2>/dev/null | grep -v "block-${BLOCK_INDEX}\.log$" | sort -V | tail -n 1 || true)"

echo "block=$BLOCK_INDEX role=command start=$(date -u +%FT%TZ) prev=${PREV_LOG:-none}" >> "$LOG"
trap 'echo "block=$BLOCK_INDEX role=command stop=$(date -u +%FT%TZ)" >> "$LOG"; exit 0' TERM INT

tick=0
while :; do
  tick=$((tick + 1))
  carried="none"
  if [ -n "$PREV_LOG" ] && [ -f "$PREV_LOG" ]; then
    carried="$(tail -n 1 "$PREV_LOG" 2>/dev/null || echo none)"
  fi
  line="block=$BLOCK_INDEX tick=$tick ts=$(date -u +%FT%TZ) prev_log=${PREV_LOG:-none} carried=${carried:-none}"
  printf '%s\n' "$line" >> "$LOG"
  printf '%s\n' "$line" >> "$AGENT_HEARTBEAT"
  if [ "$DEMO_TICKS" -gt 0 ] && [ "$tick" -ge "$DEMO_TICKS" ]; then
    echo "block=$BLOCK_INDEX role=command status=complete ticks=$tick" >> "$LOG"
    exit 0
  fi
  sleep 15
done
