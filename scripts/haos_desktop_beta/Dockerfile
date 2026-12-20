# Same immutable multi-architecture runtime already used by the private Portal.
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="app" io.hass.arch="${BUILD_ARCH}"
WORKDIR /opt/ltm
COPY distrikt ./distrikt
COPY scripts ./scripts
COPY portal ./portal
COPY shared ./shared
RUN python -m pip install --no-cache-dir --only-binary=:all: -r portal/requirements.txt \
    && python -m pip check
COPY container_boot.py runner.py index.html operator.js operator.css ./
ENV HOME=/nonexistent PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "/opt/ltm/container_boot.py"]
