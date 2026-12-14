#!/bin/sh
# Keeps the copies of the shared skill in step and checks every manifest parses. Run from anywhere: sh plugins/check.sh
cd "$(dirname "$0")/.." || exit 1
for f in plugins/claude-code/skills/beeherd/SKILL.md plugins/codex/skills/beeherd/SKILL.md; do
  cmp -s plugins/shared/SKILL.md "$f" || { echo "differs from plugins/shared/SKILL.md: $f"; exit 1; }
done
python3 -I - <<'PY' || exit 1
import json, sys
body = open("plugins/shared/SKILL.md").read().split("---\n", 2)[2].lstrip("\n")
if body != open("plugins/gemini/GEMINI.md").read():
    sys.exit("plugins/gemini/GEMINI.md differs from the body of plugins/shared/SKILL.md")
for f in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json", "gemini-extension.json",
          "plugins/claude-code/.claude-plugin/plugin.json", "plugins/claude-code/.mcp.json", "plugins/claude-code/mcp-stdio.json",
          "plugins/codex/.codex-plugin/plugin.json", "plugins/codex/.mcp.json"):
    json.load(open(f))
PY
echo "plugins ok"
