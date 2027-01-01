#!/usr/bin/env bash
# Example agent entry point.  Wire this to your real agent/CLI.
#
# Environment provided by the day loop supervisor:
#   TASK_FILE, BLOCK_INDEX, BLOCK_START_EPOCH, BLOCK_END_EPOCH,
#   RUN_ID, RUN_DIR, WORKSPACE
#
# This placeholder intentionally fails so a misconfigured relay cannot look
# like it is running.  Replace the body with your real command, for example:
#   exec hermes gateway run --accept-hooks --external-supervisor
set -euo pipefail
: "${TASK_FILE:?TASK_FILE is not set; configure AGENT_COMMAND}"
echo "run_agent_turn: no real agent configured (TASK_FILE=$TASK_FILE)" >&2
echo "run_agent_turn: set the AGENT_COMMAND input or repository variable AGENT_COMMAND" >&2
exit 2
