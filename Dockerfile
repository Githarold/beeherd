# BeeHerd: standard library only, so the image is Python and our files.
FROM python:3.13-alpine
RUN adduser -D -u 10001 bee && mkdir /data && chown bee /data
WORKDIR /app
COPY beeherd.py view.html view.css view.js ./
COPY i18n ./i18n
COPY fonts ./fonts
RUN printf '#!/bin/sh\nexec python3 /app/beeherd.py "$@"\n' > /usr/local/bin/beeherd && chmod 755 /usr/local/bin/beeherd
USER bee
ENV BEEHERD_HOME=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8790
ENTRYPOINT ["python3", "beeherd.py"]
# Inside the container it must listen on all interfaces; publish it on the host's 127.0.0.1 (see README).
CMD ["serve", "--host", "0.0.0.0"]
