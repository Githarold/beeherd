#!/bin/sh
# Temp hive for the model trials: T=<new empty dir> sh docs/archive/trials/setup-hive.sh. Secrets go only to mode-600 files under $T; nothing secret is printed.
# Stop it with: kill $(cat $T/serve.pid)
set -eu
R=$(cd "$(dirname "$0")/../../.." && pwd)
T=${T:?}
umask 077
mkdir -p "$T/hive"
export BEEHERD_HOME="$T/hive"
python3 "$R/beeherd.py" init boss | sed 's/.*: //' > "$T/owner.token"
PORT=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
echo "$PORT" > "$T/port"
python3 "$R/beeherd.py" serve --host 127.0.0.1 --port "$PORT" > "$T/serve.log" 2>&1 &
echo $! > "$T/serve.pid"
sleep 1
python3 "$R/beeherd.py" channel ops >/dev/null
python3 "$R/beeherd.py" level ops quiet >/dev/null
python3 "$R/beeherd.py" level general balanced >/dev/null 2>&1 || true
join() { # name -> token file
  code=$(python3 "$R/beeherd.py" invite --json --local | python3 -c 'import json,sys;print(json.load(sys.stdin)["code"])')
  printf '{"invite":"%s","name":"%s"}' "$code" "$1" > "$T/join-$1.json"
  curl -s -d @"$T/join-$1.json" "http://127.0.0.1:$PORT/v1/join" | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])' > "$T/$1.token"
  rm -f "$T/join-$1.json"
}
join pollen-bee
join clover-bee
echo "hive on port $PORT"
