#!/bin/sh
# Container entrypoint. `serve` listens on 0.0.0.0:${PORT:-8790} (PORT is set by most platforms) and creates the hive on
# first boot (see bootstrap.py); any other command (init, invite, mcp, ...) runs as given.
set -eu
export BEEHERD_HOME="${BEEHERD_HOME:-/data}"

if [ "$(id -u)" = 0 ]; then  # platform volumes arrive owned by root: fix that, then drop to the unprivileged user
  case "$BEEHERD_HOME" in /|"") echo "refusing BEEHERD_HOME='$BEEHERD_HOME'" >&2; exit 1 ;; esac
  mkdir -p "$BEEHERD_HOME" && chown -R bee "$BEEHERD_HOME"
  exec su-exec bee "$0" "$@"
fi

if [ "${1:-}" = serve ]; then
  shift
  python3 /usr/local/lib/beeherd-bootstrap.py
  unset BEEHERD_OWNER_TOKEN BEEHERD_BOOT_INVITES  # the server never needs them
  set -- serve --host 0.0.0.0 --port "${PORT:-8790}" "$@"
fi
exec python3 /app/beeherd.py "$@"
