# Changelog

## 1.1.0

* Unified version baseline above legacy `1.0.1-dev.*` (`main`) and `0.1.0-dev.*` (`dev`) releases (marked breaking for legacy flat-schema `1.0.1-dev.*` installs).
* Hardened OAuth validation, pooled `httpx` lifespan client, self-healing SSE session recovery, non-cancelling SSE keepalives, uvicorn `--timeout-keep-alive 75`, and `GET /health` (`?deep=true`).
* Migrated Dockerfile to multi-arch `ghcr.io/home-assistant/base-python:3.14-alpine3.24` with Docker `HEALTHCHECK` and Supervisor `watchdog:`.
* Updated `run.sh` to `#!/command/with-contenv bashio` with LF line endings and added `network:` descriptions in `translations/en.yaml`.
* Sanitized docs/manifests and modernized CI workflows (SHA-pinned BuildKit builder + addon linter + Renovate).
