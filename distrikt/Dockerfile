FROM ghcr.io/home-assistant/base:3.22
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="app" io.hass.arch="${BUILD_ARCH}"
RUN apk add --no-cache python3 tesseract-ocr tesseract-ocr-data-dan tesseract-ocr-data-eng
ARG LTM_OVERTURE_PREVIEW=0
RUN if [ "$LTM_OVERTURE_PREVIEW" = "1" ]; then \
      apk add --no-cache py3-pip && \
      python3 -m venv /opt/ltm-overture && \
      /opt/ltm-overture/bin/pip install --no-cache-dir --only-binary=:all: overturemaps==2.1.1 certifi==2026.11.20 pyarrow==26.0.1; \
    fi
ENV PATH="/opt/ltm-overture/bin:${PATH}"

WORKDIR /opt/distrikt
COPY app ./app
COPY templates ./templates
COPY run.sh /run.sh
RUN chmod a+x /run.sh
CMD ["/run.sh"]
