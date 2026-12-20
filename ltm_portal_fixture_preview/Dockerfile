# Private, staged test only: no registry image and no published host port.
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
LABEL io.hass.type="addon" \
      io.hass.version="0.1.0" \
      io.hass.name="LTM Portal fictional Supervisor preview"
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
LABEL org.opencontainers.image.revision="0cd2f80fb12dd2cc433d2485da0966dce9ddbe08"
