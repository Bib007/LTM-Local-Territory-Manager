# Normal private Portal Beta 1. No published host port or embedded credentials.
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
LABEL io.hass.type="addon" \
      io.hass.version="2.0.0-beta.18" \
      io.hass.name="LTM Portal private fictional Beta 1"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONNOUSERSITE=1 HOME=/data/ltm2-private-home
WORKDIR /opt/ltm
COPY portal/requirements.txt portal/requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r portal/requirements.txt \
    && python -m pip check \
    && groupadd --gid 10001 ltmfixture \
    && useradd --uid 10001 --gid 10001 --home-dir /data/ltm2-private-home --no-create-home --shell /usr/sbin/nologin ltmfixture
COPY portal/ portal/
# Bootstrap creates only this app's own directory, then permanently drops uid/gid.
ENTRYPOINT ["python", "-m", "portal.container.haos_preview"]
COPY scripts/ scripts/
COPY shared/ shared/
COPY content.mjs /opt/ltm/content.mjs
ENV LTM_PRIVATE_DEVICE_PREVIEW=1

ARG TARGETARCH
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) sha=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2 ;; \
      arm64) sha=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947 ;; \
      *) exit 2 ;; \
    esac; \
    python -c 'from sys import argv; from urllib.request import urlretrieve; urlretrieve(argv[1], argv[2])' \
      "https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-$TARGETARCH" \
      /usr/local/bin/cloudflared; \
    echo "$sha  /usr/local/bin/cloudflared" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/cloudflared; \
    cloudflared --version
ENV LTM_PUBLIC_BETA_PREVIEW=1

COPY distrikt/app/ distrikt/app/
ENV PYTHONPATH=/opt/ltm:/opt/ltm/distrikt/app LTM_PRIVATE_PAIR_CANDIDATE=1
LABEL org.opencontainers.image.revision="1a69a258c3607f4d9bc82e9159bd530f1e412d08"

ENV LTM_CONGREGATION_CARD_REHEARSAL=1

ENV LTM_OPENING_RENEWAL_REHEARSAL=1
