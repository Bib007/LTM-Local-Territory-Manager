FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ARG BUILD_ARCH
LABEL io.hass.type="app" io.hass.version="2.0.0-beta.18" io.hass.arch="${BUILD_ARCH}"
WORKDIR /opt/distrikt
COPY portal/requirements.txt portal/requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r portal/requirements.txt && python -m pip check
COPY app ./app
COPY app ./distrikt/app
COPY templates ./templates
COPY translations ./translations
COPY portal ./portal
COPY scripts ./scripts
COPY shared ./shared
COPY run.sh normal_private_beta.py operator_legacy_import.py paired_runtime.py source-commit.txt ./
# Standalone pairing and witness probes use the same immutable module roots as the launcher.
ENV LTM_PRIVATE_PAIR_CANDIDATE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/distrikt:/opt/distrikt/app
USER 0:0
CMD ["/opt/distrikt/run.sh"]
LABEL org.opencontainers.image.revision="1a69a258c3607f4d9bc82e9159bd530f1e412d08"

ENV LTM_CONGREGATION_CARD_REHEARSAL=1

ENV LTM_OPENING_RENEWAL_REHEARSAL=1
