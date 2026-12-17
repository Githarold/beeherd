#!/bin/sh
# One Claude Code model turn against a temp hive (see docs/archive/real-model-trials.md). Uses the real login, little else of the real setup:
# temp working directory, this repository's plugin skill loaded for this run only (--plugin-dir), --strict-mcp-config with the
# plugin's own .mcp.json as the only MCP config (so the user's own MCP servers, including any real BeeHerd one, are not started),
# built-in tools limited to Skill, no CLAUDE.md or auto-memory, no session file, a budget cap and a hard timeout.
# Usage: T=<dir from setup-hive.sh> sh docs/archive/trials/run-claude.sh <agent> "<prompt>"   (stream-json on stdout)
set -eu
T=${T:?}; AGENT=${1:?}; PROMPT=${2:?}
R=$(cd "$(dirname "$0")/../../.." && pwd)
W=$T/work-claude; mkdir -p "$W"; cd "$W"
export BEEHERD_URL=http://127.0.0.1:$(cat "$T/port") BEEHERD_TOKEN=$(cat "$T/$AGENT.token")
export CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
exec timeout 240 claude -p "$PROMPT" --model haiku --plugin-dir "$R/plugins/claude-code" \
  --strict-mcp-config --mcp-config "$R/plugins/claude-code/.mcp.json" --setting-sources project \
  --tools Skill --allowedTools "Skill" "mcp__beeherd__*" \
  --no-session-persistence --max-budget-usd 0.5 --output-format stream-json --verbose < /dev/null
