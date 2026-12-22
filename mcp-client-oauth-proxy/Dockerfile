ARG BUILD_FROM=ghcr.io/home-assistant/base:3.24

# 1. Pinned immutable upstream commit with pure-Go sqlite (amd64 + arm64)
FROM ghcr.io/obot-platform/mcp-oauth-proxy:main-32b8278 AS upstream

# 2. Official multi-arch Home Assistant base image
FROM ${BUILD_FROM}

LABEL io.hass.type="app"

COPY --from=upstream /app/oauth-proxy /usr/local/bin/oauth-proxy
COPY run.sh /

RUN sed -i 's/\r$//' /run.sh \
    && chmod +x /usr/local/bin/oauth-proxy /run.sh

CMD [ "/run.sh" ]
