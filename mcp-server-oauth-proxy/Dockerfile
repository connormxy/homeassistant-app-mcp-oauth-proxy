ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.14-alpine3.24
FROM ${BUILD_FROM}

LABEL io.hass.type="app"

COPY proxy.py /app/proxy.py
COPY run.sh /run.sh

RUN pip3 install --no-cache-dir --prefer-binary \
        --find-links https://wheels.home-assistant.io/musllinux/ \
        fastapi uvicorn httpx python-multipart \
    && sed -i 's/\r$//' /run.sh \
    && chmod +x /run.sh

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8090/health || exit 1

CMD [ "/run.sh" ]
