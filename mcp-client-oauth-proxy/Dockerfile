ARG BUILD_FROM=ghcr.io/home-assistant/base:3.24

# 1. Pinned upstream commit tag with pure-Go sqlite (amd64 + arm64)
FROM ghcr.io/obot-platform/mcp-oauth-proxy:main-32b8278 AS upstream

# 2. Official multi-arch Home Assistant base image
FROM ${BUILD_FROM}

LABEL io.hass.type="app"

COPY --from=upstream /app/oauth-proxy /usr/local/bin/oauth-proxy
COPY LICENSE /usr/share/licenses/obot-mcp-oauth-proxy/LICENSE
COPY run.sh /run.sh

RUN sed -i 's/\r$//' /run.sh \
    && chmod +x /usr/local/bin/oauth-proxy /run.sh

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8090/health || exit 1

CMD [ "/run.sh" ]
