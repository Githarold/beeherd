# BeeHerd: standard library only, so the image is Python and our files.
FROM python:3.13-alpine
RUN apk add --no-cache su-exec && adduser -D -u 10001 bee && mkdir /data && chown bee /data
WORKDIR /app
COPY beeherd.py view.html view.css view.js live.js pwa.js sw.js manifest.webmanifest ./
COPY beeherd ./beeherd
COPY icons ./icons
COPY i18n ./i18n
COPY fonts ./fonts
COPY deploy/bootstrap.py /usr/local/lib/beeherd-bootstrap.py
COPY deploy/entrypoint.sh /usr/local/bin/beeherd-entrypoint
# `docker exec <c> beeherd ...` starts as root; run it as the user that owns /data so it never leaves root-owned files there.
RUN printf '#!/bin/sh\nif [ "$(id -u)" = 0 ]; then exec su-exec bee python3 /app/beeherd.py "$@"; fi\nexec python3 /app/beeherd.py "$@"\n' \
      > /usr/local/bin/beeherd && chmod 755 /usr/local/bin/beeherd /usr/local/bin/beeherd-entrypoint
# The entrypoint starts as root only to fix the ownership of a mounted volume, then runs everything as `bee`
# (also fine with `docker run --user 10001`). No VOLUME line: some platforms reject it; mount a volume on /data.
ENV BEEHERD_HOME=/data PYTHONUNBUFFERED=1
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD wget -q -O /dev/null "http://127.0.0.1:${PORT:-8790}/" || [ $? -eq 8 ]
ENTRYPOINT ["/usr/local/bin/beeherd-entrypoint"]
# On all interfaces inside the container; publish it on the host's 127.0.0.1 (see README).
CMD ["serve"]
