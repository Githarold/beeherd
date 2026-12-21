#!/bin/sh
# The self-update flow of a built binary, against a fake release on 127.0.0.1 (CI runs it on every platform, Windows too):
#   deploy/test-update.sh dist/beeherd-<os>-<arch>[.exe] [release binary]
# With a second binary built as version 99.0.0, it also checks that the restarted server is the new one.
# The running server sees "99.0.0", the owner asks for the update, the binary checks SHA256SUMS, test-runs the download,
# backs up the hive, swaps itself (Windows: renames the running .exe to .old first) and restarts on the same port.
set -eu
bin=$1; rel=${2:-$1}; name=$(basename "$bin")
py=$(command -v python3 || command -v python)
t=$(mktemp -d); command -v cygpath >/dev/null && t=$(cygpath -m "$t")  # Windows: C:/... for both bash and the .exe
mkdir "$t/rel" "$t/app"
cp "$bin" "$t/app/$name"; cp "$rel" "$t/rel/$name"
"$py" - "$t/rel" "$name" <<'EOF'
import hashlib, json, sys, pathlib
d, n = pathlib.Path(sys.argv[1]), sys.argv[2]
(d / "SHA256SUMS").write_text(f"{hashlib.sha256((d / n).read_bytes()).hexdigest()}  {n}\n")
u = "http://127.0.0.1:8801/"
(d / "latest.json").write_text(json.dumps({"tag_name": "v99.0.0", "assets": [
    {"name": n, "browser_download_url": u + n}, {"name": "SHA256SUMS", "browser_download_url": u + "SHA256SUMS"}]}))
EOF
"$py" -m http.server 8801 --bind 127.0.0.1 -d "$t/rel" >/dev/null 2>&1 & web=$!
# macOS: http.server binds, then looks up the host name (can take 30 s+) before it listens; wait for it
i=0; until curl -fsS -o /dev/null http://127.0.0.1:8801/latest.json 2>/dev/null; do i=$((i+1)); [ $i -lt 120 ] || { echo "release server did not start"; exit 1; }; sleep 1; done
export BEEHERD_HOME="$t/hive" BEEHERD_UPDATE_URL=http://127.0.0.1:8801/latest.json
app="$t/app/$name"
"$app" init smoke >/dev/null; tok=$(cat "$t/hive/owner-token")
"$app" update --check | grep -q -- "-> 99.0.0"
"$app" serve --port 8802 >"$t/serve.log" 2>&1 &
stop() { kill $web 2>/dev/null || true; pkill -f "$name serve" 2>/dev/null || taskkill //F //IM "$name" >/dev/null 2>&1 || true; }
trap stop EXIT
view() { curl -fsS -H "authorization: Bearer $tok" http://127.0.0.1:8802/v1/view; }
i=0; until view 2>/dev/null | grep -q '"latest": *"99.0.0"'; do i=$((i+1)); [ $i -lt 60 ] || { echo "no update banner"; cat "$t/serve.log"; exit 1; }; sleep 1; done
code=$(curl -sS -o "$t/r.json" -w '%{http_code}' -X POST -H "authorization: Bearer $tok" http://127.0.0.1:8802/v1/update)
[ "$code" = 202 ] || { echo "POST /v1/update: $code $(cat "$t/r.json")"; exit 1; }
sleep 3
i=0; until view >/dev/null 2>&1; do i=$((i+1)); [ $i -lt 90 ] || { echo "server did not come back"; cat "$t/serve.log"; exit 1; }; sleep 1; done
ls -d "$t"/hive.bak-* >/dev/null  # the hive was backed up before the swap
"$app" --version
ls "$t/app"
if [ "$rel" != "$bin" ]; then  # the server that came back is the new build: nothing newer to offer any more
  "$app" --version | grep -q "beeherd 99.0.0"
  i=0; while view | grep -q '"update"'; do i=$((i+1)); [ $i -lt 30 ] || { echo "old version still serving"; exit 1; }; sleep 1; done
fi
echo "update flow ok: $(cat "$t/r.json")"
